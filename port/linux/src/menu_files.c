/*
MENU_FILES.C

The menus written in XML (halo_menus.h): the files embedded from
port/assets/menus (menu_files.h), each replaced by a file of the same name
in a menus folder beside config.toml, and on the desktop any other .xml file
there too, read with Expat (port/third_party/expat) into the description the
game builds its widget tags from (port/linux/game/menu_tags.c).

Only the files' shape is checked here: their elements, which attributes
each may have, and numbers; the game checks what the names mean, against
the loaded map. Any problem is logged with its file and line, and then no
file is used: the game keeps its own menus.

Also the menus' art: the PNGs of their bitmaps' frames, each drawn for the
D3D texture the game made for it (menu_art_texture, xbox_textures.c), as the
high-res HUD's are (hud_hires.c).
*/

#include "halo_menus.h"
#include "halo_menu_meta.h"
#include "menu_geometry.h"
#include "hud_hires.h"
#include "menu_files.h"
#include "menu_platform.h"
#include "menu_live_rows.h"
#include "platform.h"
#include "port_config.h"
#include "xgpu.h"
#include "gpu.h"

#include "expat.h"

#include <SDL3/SDL.h>
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAXIMUM_DEPTH 32
#define MAXIMUM_ART 1024

/* ---------- the files */

struct menu_file
{
	char *path;
	const unsigned char *data;
	unsigned long size;
	int loaded;
};

static struct menu_file *files;
static long file_count;
static char folder[1024];

static long file_find(const char *path)
{
	long index;

	for (index = 0; index < file_count; index++)
	{
		if (!strcmp(files[index].path, path))
			return index;
	}
	return -1;
}

/* the file's index, or -1 when out of memory (and a loaded file's data is
freed) */
static long file_add(const char *path, const unsigned char *data, unsigned long size, int loaded)
{
	long index = file_find(path);

	if (index < 0)
	{
		struct menu_file *grown = realloc(files, (file_count + 1) * sizeof(*files));
		char *name = strdup(path);

		if (!grown || !name)
		{
			platform_log("menus: out of memory for %s", path);
			if (grown)
				files = grown;
			free(name);
			if (loaded)
				free((void *)data);
			return -1;
		}
		files = grown;
		index = file_count++;
		files[index].path = name;
	}
	else if (files[index].loaded)
	{
		free((void *)files[index].data);
	}
	files[index].data = data;
	files[index].size = size;
	files[index].loaded = loaded;
	return index;
}

static unsigned char *file_read(const char *path, unsigned long *size)
{
#if defined(HALO_ANDROID) || defined(HALO_ILP32)
	FILE *file = fopen(path, "rb");
	unsigned char *data = NULL;
	long length;

	if (!file)
		return NULL;
	if (fseek(file, 0, SEEK_END) == 0 && (length = ftell(file)) >= 0 && fseek(file, 0, SEEK_SET) == 0)
	{
		data = malloc((size_t)length + 1);
		if (data && fread(data, 1, (size_t)length, file) == (size_t)length)
		{
			*size = (unsigned long)length;
		}
		else
		{
			free(data);
			data = NULL;
		}
	}
	fclose(file);
	return data;
#else
	size_t length = 0;
	void *loaded = SDL_LoadFile(path, &length);
	unsigned char *data;

	if (!loaded)
		return NULL;
	data = malloc(length + 1);
	if (data)
		memcpy(data, loaded, length);
	SDL_free(loaded);
	*size = (unsigned long)length;
	return data;
#endif
}

/* the embedded files, then those of the menus folder: one of the same name
replaces an embedded one, and (on the desktop, where the folder can be
listed) another .xml file is added */
static void files_gather(void)
{
	unsigned int index;
	char path[1200];

	config_folder(folder, sizeof(folder));
	snprintf(folder + strlen(folder), sizeof(folder) - strlen(folder), "menus");
	for (index = 0; index < menu_files_embedded_count; index++)
	{
		const struct menu_file_embedded *embedded = &menu_files_embedded[index];
		unsigned long size = 0;
		unsigned char *data;

		snprintf(path, sizeof(path), "%s/%s", folder, embedded->path);
		data = file_read(path, &size);
		if (data)
		{
			platform_log("menus: %s replaces the built-in one", path);
			file_add(embedded->path, data, size, 1);
		}
		else
		{
			file_add(embedded->path, (const unsigned char *)embedded->data, embedded->size, 0);
		}
	}
#if !defined(HALO_ANDROID) && !defined(HALO_ILP32)
	{
		/* (the folder's own and its folders': SDL's * does not cross a /) */
		static const char *const patterns[] = { "*.xml", "*/*.xml" };
		int pattern;

		for (pattern = 0; pattern < 2; pattern++)
		{
		int count = 0;
		char **names = SDL_GlobDirectory(folder, patterns[pattern], 0, &count);
		int name;

		for (name = 0; names && name < count; name++)
		{
			unsigned long size = 0;
			unsigned char *data;

			if (file_find(names[name]) >= 0)
				continue;
			snprintf(path, sizeof(path), "%s/%s", folder, names[name]);
			data = file_read(path, &size);
			if (data)
			{
				platform_log("menus: adding %s", path);
				file_add(names[name], data, size, 1);
			}
		}
		SDL_free(names);
		}
	}
#endif
}

/* whether a bitmap's path stays inside the menus folder: relative, with no
drive (c:) and no .. (nor Windows' spellings of it, such as ".. ") */
static int path_inside_folder(const char *path)
{
	const char *component = path;

	if (!*path || *path == '/' || *path == '\\' || strchr(path, ':'))
		return 0;
	while (*component)
	{
		size_t length = strcspn(component, "/\\");

		/* (only dots and spaces, but a lone .) */
		if (length && strspn(component, ". ") == length && !(length == 1 && *component == '.'))
			return 0;
		component += length;
		component += strspn(component, "/\\");
	}
	return 1;
}

/* a file's data (a bitmap's PNG, by the path its <bitmap> gives): the
menus folder's, else the embedded one */
static const unsigned char *file_data(const char *path, unsigned long *size)
{
	long index;

	if (!path_inside_folder(path))
	{
		platform_log("menus: %s is not a path inside the menus folder", path);
		return NULL;
	}
	index = file_find(path);
	if (index < 0)
	{
		char full[1200];
		unsigned char *data;

		snprintf(full, sizeof(full), "%s/%s", folder, path);
		data = file_read(full, size);
		if (!data)
			return NULL;
		index = file_add(path, data, *size, 1);
		if (index < 0)
			return NULL;
	}
	*size = files[index].size;
	return files[index].data;
}

/* ---------- reading */

enum element
{
	_element_none,
	_element_menus,
	_element_bitmap,
	_element_frame,
	_element_strings,
	_element_string,
	_element_widget,
	_element_child,
	_element_on,
	_element_data,
	_element_conditional,
	_element_replace,
	_element_patch,
	_element_patch_row,
	_element_bar,
	_element_action,
	_element_title,
	_element_back,
};

/* an attribute an element may have: its text (text) or number (number,
with given set when it is there) */
struct attribute
{
	const char *name;
	const char **text;
	long *number;
	long *given;
};

struct reader
{
	struct halo_menus menus;
	const char *file;
	XML_Parser parser;
	int failed;
	/* the open elements, and the widget, bitmap or strings each is in */
	enum element elements[MAXIMUM_DEPTH];
	long owners[MAXIMUM_DEPTH];
	int depth;
	/* how deep inside an element for the other platform we are (0: not) */
	int skipping;
	/* the open <bitmap> has frames= (its <frame>s cannot be added too) */
	int bitmap_frames_attribute;
	/* each widget's last child, handler, input, conditional and replace,
	for adding the next */
	long *last_child, *last_handler, *last_input, *last_conditional, *last_replace;
};

static void reader_error(struct reader *reader, const char *format, ...)
{
	char message[512];
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(message, sizeof(message), format, arguments);
	va_end(arguments);
	if (!reader->failed)
	{
		platform_log("menus: %s:%lu: %s", reader->file,
			(unsigned long)XML_GetCurrentLineNumber(reader->parser), message);
	}
	reader->failed = 1;
	XML_StopParser(reader->parser, XML_FALSE);
}

static char *copy_length(const char *text, size_t length)
{
	char *result = malloc(length + 1);

	if (result)
	{
		memcpy(result, text, length);
		result[length] = 0;
	}
	return result;
}

static char *copy(const char *text)
{
	return text ? copy_length(text, strlen(text)) : NULL;
}

static int parse_long(struct reader *reader, const char *name, const char *text, long *value)
{
	char *end;

	errno = 0;
	*value = strtol(text, &end, 10);
	if (!*text || *end)
	{
		reader_error(reader, "%s=\"%s\" is not a whole number", name, text);
		return 0;
	}
	/* (the tags keep them in shorts) */
	if (errno == ERANGE || *value < -32768 || *value > 32767)
	{
		reader_error(reader, "%s=\"%s\" is out of range (-32768 to 32767)", name, text);
		return 0;
	}
	return 1;
}

/* the element's attributes into the table's fields; one not in the table
(but platform, which for_this_platform reads) is an error */
static void read_attributes(struct reader *reader, const char *element, const XML_Char **attributes,
	const struct attribute *table, size_t count)
{
	int index;

	for (index = 0; attributes[index] && !reader->failed; index += 2)
	{
		const char *name = attributes[index], *value = attributes[index + 1];
		size_t field;

		if (!strcmp(name, "platform"))
			continue;
		for (field = 0; field < count; field++)
		{
			if (strcmp(name, table[field].name))
				continue;
			if (table[field].text)
			{
				*table[field].text = copy(value);
				if (!*table[field].text)
					reader_error(reader, "out of memory");
			}
			else if (parse_long(reader, name, value, table[field].number) && table[field].given)
				*table[field].given = 1;
			break;
		}
		if (field == count)
			reader_error(reader, "<%s> has no attribute %s", element, name);
	}
}

static long current_line(struct reader *reader)
{
	return (long)XML_GetCurrentLineNumber(reader->parser);
}

/* ---------- text by ID (docs: the i18n string catalog design, 0.7.0 part)

An element may name its text's catalog ID (id=, text_id=, description_id=, and for the pipe lists
strings_ids= and help_ids=, one ID per entry). With English active (debug.language empty or en) the
element's inline text is used as it is and no table is consulted. */

enum language
{
	_language_english,
	_language_pseudo,
	_language_table,
};

static enum language menu_language;
static const struct halo_menu_translation *menu_translations;
static size_t menu_translation_count;
static int menu_language_warned;
static int menu_language_explicit;

static void language_warn_once(const char *format, const char *detail)
{
	if (menu_language_warned)
		return;
	menu_language_warned = 1;
	platform_log(format, detail);
}

/* a table sorted by ID, without duplicates */
static int translations_valid(const struct halo_menu_translation *table, size_t count)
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

static void language_select(const char *name, const struct halo_menu_translation *table, size_t count)
{
	menu_language = _language_english;
	menu_translations = NULL;
	menu_translation_count = 0;
	menu_language_warned = 0;
	if (!name || !*name || !strcmp(name, "en"))
		return;
	if (!strcmp(name, "en-XA"))
		menu_language = _language_pseudo;
	else if (!table)
		language_warn_once("menus: no text for language %s; using English", name);
	else if (!translations_valid(table, count))
		language_warn_once("menus: the text table for %s is malformed; using English", name);
	else
	{
		menu_language = _language_table;
		menu_translations = table;
		menu_translation_count = count;
	}
}

void halo_menus_use_language(const char *name, const struct halo_menu_translation *table, size_t count)
{
	menu_language_explicit = 1;
	language_select(name, table, count);
}

/* en-XA: each string in brackets, its vowels doubled and hyphens added (ASCII the disc fonts certainly carry), about a third longer; placeholders
({name}), backslash-n, newlines and the | codes (| and the character after it) are left as they are */
static char *pseudo_locale(const char *text)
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

static const char *localize_one(const char *id, const char *inline_text)
{
	const struct halo_menu_translation *found = NULL;
	size_t low = 0, high = menu_translation_count;
	char *result;

	if (!id || !inline_text || menu_language == _language_english)
		return inline_text;
	if (menu_language == _language_pseudo)
	{
		result = pseudo_locale(inline_text);
		return result ? result : inline_text;
	}
	while (low < high)
	{
		size_t middle = (low + high) / 2;
		int order = strcmp(id, menu_translations[middle].id);

		if (!order)
		{
			found = &menu_translations[middle];
			break;
		}
		if (order < 0)
			high = middle;
		else
			low = middle + 1;
	}
	if (!found)
	{
		language_warn_once("menus: no translation for %s (and maybe more); using the inline text", id);
		return inline_text;
	}
	result = copy(found->text);
	return result ? result : inline_text;
}

static size_t pipe_count(const char *text)
{
	size_t count = 1;

	for (; *text; text++)
		count += *text == '|';
	return count;
}

/* an attribute's text by its ID attribute (or the inline text if it has none) */
static const char *localize(const char *id, const char *inline_text)
{
	return localize_one(id, inline_text);
}

/* a pipe list by its IDs, entry by entry; the caller has checked the count */
static const char *localize_list(const char *ids, const char *inline_list)
{
	char *result, *id_copy, *id_cursor, *save;
	const char *cursor;
	size_t size, used = 0;

	if (!ids || !inline_list || menu_language == _language_english)
		return inline_list;
	size = strlen(inline_list) * 3 + 64;
	result = malloc(size);
	id_copy = copy(ids);
	if (!result || !id_copy)
	{
		free(result);
		free(id_copy);
		return inline_list;
	}
	result[0] = 0;
	cursor = inline_list;
	id_cursor = id_copy;
	for (;;)
	{
		const char *bar = strchr(cursor, '|');
		char *id_bar = strchr(id_cursor, '|');
		size_t length = bar ? (size_t)(bar - cursor) : strlen(cursor);
		char *piece = copy_length(cursor, length);
		const char *text;
		size_t text_length;

		if (id_bar)
			*id_bar = 0;
		text = piece ? localize_one(id_cursor, piece) : "";
		if (piece && strchr(text, '|'))
		{
			/* a translation that holds the separator would shift every entry after it */
			language_warn_once("menus: the translation for %s holds a |; using the inline text", id_cursor);
			text = piece;
		}
		text_length = strlen(text);
		if (used + text_length + 2 > size)
		{
			size = (used + text_length + 2) * 2;
			save = realloc(result, size);
			if (!save)
			{
				free(result);
				free(id_copy);
				free(piece);
				return inline_list;
			}
			result = save;
		}
		memcpy(result + used, text, text_length);
		used += text_length;
		free(piece);
		if (!bar || !id_bar)
			break;
		result[used++] = '|';
		cursor = bar + 1;
		id_cursor = id_bar + 1;
	}
	result[used] = 0;
	free(id_copy);
	return result;
}

/* the IDs for a pipe list, or none (with a warning) when their count is not the list's:
a bad ID attribute costs that list its translation, never the menu files */
static const char *ids_usable(struct reader *reader, const char *name, const char *ids, const char *list)
{
	if (!ids)
		return NULL;
	if (!list)
		platform_log("menus: %s:%lu: %s needs the attribute it names; using the inline text", reader->file,
			(unsigned long)XML_GetCurrentLineNumber(reader->parser), name);
	else if (pipe_count(ids) != pipe_count(list))
		platform_log("menus: %s:%lu: %s has %lu IDs for %lu entries; using the inline text", reader->file,
			(unsigned long)XML_GetCurrentLineNumber(reader->parser), name, (unsigned long)pipe_count(ids),
			(unsigned long)pipe_count(list));
	else
		return ids;
	return NULL;
}

/* whether the element is for this platform (its platform attribute) */
static int for_this_platform(struct reader *reader, const XML_Char **attributes)
{
	int index;

	for (index = 0; attributes[index]; index += 2)
	{
		if (!strcmp(attributes[index], "platform"))
		{
			const char *platform = attributes[index + 1];
			int matches = menu_platform_matches(platform);

			if (matches < 0)
			{
				reader_error(reader, "platform=\"%s\" is not \"desktop\", \"android\", \"apple\", \"cloud_saves\", \"send_log\", \"quit\", \"mac_app\", \"tvos\" or \"keyboard\", or one of them led by \"!\"", platform);
				return 1;
			}
			return matches;
		}
	}
	return 1;
}

/* room for one more element in an array of count; NULL when out of memory,
which fails the reading (the array is then as it was) */
static void *grow(struct reader *reader, void *array, long count, size_t size)
{
	void *grown = realloc(array, (size_t)(count + 1) * size);

	if (!grown)
		reader_error(reader, "out of memory");
	return grown;
}

static int grow_last(struct reader *reader, long **array, long count)
{
	long *grown = grow(reader, *array, count, sizeof(**array));

	if (!grown)
		return 0;
	grown[count] = HALO_MENU_NONE;
	*array = grown;
	return 1;
}

/* room in array for one more of its count elements, else the reading
function returns (out of memory: the reading has failed) */
#define GROW(reader, array, count) \
	do \
	{ \
		void *grown = grow((reader), (array), (count), sizeof(*(array))); \
		if (!grown) \
			return; \
		(array) = grown; \
	} while (0)

/* adds index to a widget's list (first, and each item's next) */
#define LIST_ADD(reader, owner, first, last, items, index) \
	do \
	{ \
		if ((reader)->last[owner] == HALO_MENU_NONE) \
			(reader)->menus.widgets[owner].first = (index); \
		else \
			(reader)->menus.items[(reader)->last[owner]].next = (index); \
		(reader)->last[owner] = (index); \
	} while (0)

static void read_bitmap(struct reader *reader, const XML_Char **attributes)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_bitmap bitmap;
	const char *frames = NULL, *whole = NULL;
	long width = 0, height = 0;
	struct attribute table[] =
	{
		{ "name", &bitmap.name }, { "frames", &frames }, { "width", NULL, &width }, { "height", NULL, &height },
		{ "whole", &whole },
	};

	memset(&bitmap, 0, sizeof(bitmap));
	bitmap.first_frame = menus->frame_count;
	bitmap.file = reader->file;
	bitmap.line = current_line(reader);
	read_attributes(reader, "bitmap", attributes, table, sizeof(table) / sizeof(*table));
	if (whole && strcmp(whole, "true"))
		reader_error(reader, "whole is \"true\", or not given");
	bitmap.whole = whole != NULL;
	reader->bitmap_frames_attribute = frames != NULL;
	/* (frames="a.png b.png", all width by height, or <frame>s) */
	while (frames && *frames && !reader->failed)
	{
		struct halo_menu_frame *grown;
		size_t length;

		frames += strspn(frames, " \t\r\n");
		length = strcspn(frames, " \t\r\n");
		if (!length)
			break;
		/* (a bitmap's count of frames is a short of the game's) */
		if (bitmap.frame_count >= 32767)
		{
			reader_error(reader, "a bitmap has too many frames");
			break;
		}
		grown = grow(reader, menus->frames, menus->frame_count, sizeof(*menus->frames));
		if (!grown)
			break;
		menus->frames = grown;
		memset(&menus->frames[menus->frame_count], 0, sizeof(*menus->frames));
		menus->frames[menus->frame_count].png = copy_length(frames, length);
		if (!menus->frames[menus->frame_count].png)
		{
			reader_error(reader, "out of memory");
			break;
		}
		menus->frames[menus->frame_count].width = width;
		menus->frames[menus->frame_count].height = height;
		menus->frame_count++;
		bitmap.frame_count++;
		frames += length;
	}
	if (!reader->failed && !bitmap.name)
		reader_error(reader, "a <bitmap> needs a name");
	GROW(reader, menus->bitmaps, menus->bitmap_count);
	menus->bitmaps[menus->bitmap_count++] = bitmap;
}

static void read_frame(struct reader *reader, const XML_Char **attributes, long owner)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_frame frame;
	struct attribute table[] =
	{
		{ "png", &frame.png }, { "cache", &frame.cache }, { "map", &frame.map }, { "index", NULL, &frame.index },
		{ "width", NULL, &frame.width }, { "height", NULL, &frame.height },
		{ "x", NULL, &frame.x }, { "y", NULL, &frame.y },
	};

	memset(&frame, 0, sizeof(frame));
	frame.index = -1;
	read_attributes(reader, "frame", attributes, table, sizeof(table) / sizeof(*table));
	/* (both: the map's bitmap where the map has it, else the png, which a game map needs) */
	if (!reader->failed && !frame.png && !frame.map)
		reader_error(reader, "a <frame> has a png or a map bitmap");
	else if (!reader->failed && frame.cache && !frame.png)
		reader_error(reader, "a <frame> with a cache has a png too: what is drawn where the cache is not there");
	else if (!reader->failed && frame.png && (frame.width <= 0 || frame.height <= 0))
		reader_error(reader, "a <frame> with a png needs width and height");
	else if (!reader->failed && frame.map && frame.index < 0)
		reader_error(reader, "a <frame> of a map bitmap needs its index");
	else if (!reader->failed && frame.map && (frame.width < 0 || frame.height < 0 || !frame.width != !frame.height))
		reader_error(reader, "a <frame> of a map bitmap is scaled to a width and a height, or neither");
	else if (!reader->failed && (frame.x || frame.y) && !frame.width)
		reader_error(reader, "only a <frame> with a width and height is placed at an x and y");
	if (!reader->failed && reader->bitmap_frames_attribute)
		reader_error(reader, "a bitmap's <frame>s and frames= cannot be mixed");
	if (frame.index < 0)
		frame.index = 0;
	if (menus->bitmaps[owner].frame_count >= 32767)
	{
		reader_error(reader, "a bitmap has too many frames");
		return;
	}
	GROW(reader, menus->frames, menus->frame_count);
	menus->frames[menus->frame_count++] = frame;
	menus->bitmaps[owner].frame_count++;
}

static void read_strings(struct reader *reader, const XML_Char **attributes)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_strings strings;
	struct attribute table[] = { { "name", &strings.name } };

	memset(&strings, 0, sizeof(strings));
	strings.first = menus->string_count;
	strings.file = reader->file;
	strings.line = current_line(reader);
	read_attributes(reader, "strings", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && !strings.name)
		reader_error(reader, "a <strings> needs a name");
	GROW(reader, menus->string_lists, menus->string_list_count);
	menus->string_lists[menus->string_list_count++] = strings;
}

static void read_string(struct reader *reader, const XML_Char **attributes, long owner)
{
	struct halo_menus *menus = &reader->menus;
	const char *text = NULL, *id = NULL;
	struct attribute table[] = { { "text", &text }, { "id", &id } };

	read_attributes(reader, "string", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && !text)
		reader_error(reader, "a <string> needs text");
	text = localize(id, text);
	GROW(reader, menus->strings, menus->string_count);
	menus->strings[menus->string_count++] = text ? text : "";
	menus->string_lists[owner].count++;
}

static void child_add(struct reader *reader, long parent, long nested, const char *widget, long x, long y,
	const char *controller, const char *shown_when, const char *disabled_when)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_child child;
	long index = menus->child_count;

	memset(&child, 0, sizeof(child));
	child.nested = nested;
	child.widget = widget;
	child.x = x;
	child.y = y;
	child.controller = controller;
	child.shown_when = shown_when;
	child.disabled_when = disabled_when;
	child.next = HALO_MENU_NONE;
	child.file = reader->file;
	child.line = current_line(reader);
	GROW(reader, menus->children, menus->child_count);
	menus->children[menus->child_count++] = child;
	LIST_ADD(reader, parent, first_child, last_child, children, index);
}

static void read_widget(struct reader *reader, const XML_Char **attributes, long parent)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_widget widget;
	long index = menus->widget_count;
	const char *child_controller = NULL, *text_id = NULL, *strings_ids = NULL;
	struct attribute table[] =
	{
		/* probe-region: widget-attribute-table */
		{ "text_id", &text_id }, { "strings_ids", &strings_ids },
		{ "name", &widget.name }, { "type", &widget.type }, { "controller", &widget.controller },
		{ "flags", &widget.flags }, { "bitmap", &widget.bitmap }, { "text", &widget.text },
		{ "strings", &widget.strings }, { "values", &widget.values }, { "setting", &widget.setting },
		{ "font", &widget.font }, { "color", &widget.color }, { "align", &widget.align },
		{ "description", &widget.description }, { "string_list", &widget.string_list },
		{ "list_flags", &widget.list_flags }, { "text_flags", &widget.text_flags },
		{ "header_bitmap", &widget.header_bitmap }, { "footer_bitmap", &widget.footer_bitmap },
		{ "header_bounds", &widget.header_bounds }, { "footer_bounds", &widget.footer_bounds },
		{ "child_controller", &child_controller }, { "row", &widget.row },
		{ "x", NULL, &widget.x }, { "y", NULL, &widget.y }, { "left", NULL, &widget.left },
		{ "top", NULL, &widget.top }, { "width", NULL, &widget.width, &widget.has_width },
		{ "height", NULL, &widget.height, &widget.has_height }, { "text_x", NULL, &widget.text_x },
		{ "text_y", NULL, &widget.text_y }, { "text_scale", NULL, &widget.text_scale }, { "auto_close", NULL, &widget.auto_close },
		{ "auto_close_fade", NULL, &widget.auto_close_fade }, { "string_index", NULL, &widget.string_index },
		{ "visible_rows", NULL, &widget.visible_rows },
		{ "strip", &widget.strip },
		{ "chip_row", &widget.chip_row }, { "chip", &widget.chip }, { "panel", &widget.panel },
		{ "chip_part", &widget.chip_part }, { "focus", &widget.focus },
		{ "picture_width", NULL, &widget.picture_width }, { "picture_height", NULL, &widget.picture_height },
		{ "edits_profile", &widget.edits_profile },
		{ "map_tile", &widget.map_tile },
		{ "row_top", NULL, &widget.row_top }, { "row_pitch", NULL, &widget.row_pitch },
		/* probe-region-end: widget-attribute-table */
	};

	memset(&widget, 0, sizeof(widget));
	widget.text_scale = -1; /* unset; an explicit text_scale is a percent from 1 to 100 */
	widget.parent = parent;
	widget.first_child = widget.first_handler = widget.first_input = HALO_MENU_NONE;
	widget.first_conditional = widget.first_replace = HALO_MENU_NONE;
	widget.file = reader->file;
	widget.line = current_line(reader);
	read_attributes(reader, "widget", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && !widget.name)
		reader_error(reader, "a <widget> needs a name");
	if (!reader->failed && text_id && !widget.text)
		reader_error(reader, "text_id needs text");
	strings_ids = ids_usable(reader, "strings_ids", strings_ids, widget.strings);
	if (!reader->failed)
	{
		widget.text = localize(text_id, widget.text);
		widget.strings = localize_list(strings_ids, widget.strings);
	}
	GROW(reader, menus->widgets, index);
	menus->widgets[index] = widget;
	menus->widget_count++;
	if (!grow_last(reader, &reader->last_child, index))
		return;
	if (!grow_last(reader, &reader->last_handler, index))
		return;
	if (!grow_last(reader, &reader->last_input, index))
		return;
	if (!grow_last(reader, &reader->last_conditional, index))
		return;
	if (!grow_last(reader, &reader->last_replace, index))
		return;
	if (parent != HALO_MENU_NONE)
		child_add(reader, parent, index, NULL, widget.x, widget.y, child_controller, NULL, NULL);
}

static void read_child(struct reader *reader, const XML_Char **attributes, long owner)
{
	const char *widget = NULL, *controller = NULL, *shown_when = NULL, *disabled_when = NULL;
	long x = 0, y = 0;
	struct attribute table[] =
	{
		{ "widget", &widget }, { "controller", &controller }, { "x", NULL, &x }, { "y", NULL, &y },
		{ "shown_when", &shown_when }, { "disabled_when", &disabled_when },
	};

	read_attributes(reader, "child", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && !widget)
		reader_error(reader, "a <child> needs a widget");
	/* (a word that is none of the table's fails the reading: a typo would leave the row always shown, or never gray) */
	if (!reader->failed && shown_when && !menu_shown_when_flag(shown_when))
		reader_error(reader, "shown_when=\"%s\" is not " MENU_SHOWN_WORDS, shown_when);
	if (!reader->failed && disabled_when && !menu_disabled_when_flag(disabled_when))
		reader_error(reader, "disabled_when=\"%s\" is not " MENU_DISABLED_WORDS, disabled_when);
	child_add(reader, owner, HALO_MENU_NONE, widget, x, y, controller, shown_when, disabled_when);
}

static void read_handler(struct reader *reader, const XML_Char **attributes, long owner)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_handler handler;
	long index = menus->handler_count;
	const char *back = NULL, *branch = NULL;
	struct attribute table[] =
	{
		{ "event", &handler.event }, { "run", &handler.run }, { "script", &handler.script },
		{ "open", &handler.open }, { "replace", &handler.replace }, { "close", &handler.close },
		{ "widget", &handler.widget }, { "focus", &handler.focus }, { "reload", &handler.reload },
		{ "sound", &handler.sound }, { "otherwise", &handler.otherwise }, { "label", &handler.label },
		{ "back", &back }, { "branch", &branch },
	};

	memset(&handler, 0, sizeof(handler));
	handler.next = HALO_MENU_NONE;
	handler.file = reader->file;
	handler.line = current_line(reader);
	read_attributes(reader, "on", attributes, table, sizeof(table) / sizeof(*table));
	if ((back && strcmp(back, "true") && strcmp(back, "false")) ||
		(branch && strcmp(branch, "true") && strcmp(branch, "false")))
		reader_error(reader, "back and branch are \"true\" or \"false\"");
	handler.back = back && !strcmp(back, "true");
	handler.branch = branch && !strcmp(branch, "true");
	if (!reader->failed && !handler.event)
		reader_error(reader, "an <on> needs an event");
	GROW(reader, menus->handlers, index);
	menus->handlers[index] = handler;
	menus->handler_count++;
	LIST_ADD(reader, owner, first_handler, last_handler, handlers, index);
}

static void read_input(struct reader *reader, const XML_Char **attributes, long owner)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_input input;
	long index = menus->input_count;
	struct attribute table[] = { { "input", &input.input } };

	memset(&input, 0, sizeof(input));
	input.next = HALO_MENU_NONE;
	input.file = reader->file;
	input.line = current_line(reader);
	read_attributes(reader, "data", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && !input.input)
		reader_error(reader, "a <data> needs an input");
	GROW(reader, menus->inputs, index);
	menus->inputs[index] = input;
	menus->input_count++;
	LIST_ADD(reader, owner, first_input, last_input, inputs, index);
}

/* a screen's button bar (<bar>): its <action>s become the bar's widgets as they are read. Each action has a
slot (x, y, b or a: its button, and its fixed place in the bar), a scope (global, select or back: where it shows on
each input, ui_widget.c), a caption, and what it does: focus="true" sends the slot's button to the focused widget
(select and back today), run= or open= (or both: run, then open unless the function fails) is the screen's handler
for that button. The reader places the glyph and
the caption in the slot (menu_geometry.h) and notes the slot and scope on both widgets, which menu_tags.c keeps in
the menus' meta records; nothing about an action is read off a widget's name. */
static const struct
{
	const char *name;
	long slot, x0, x1;
} bar_slots[] =
{
	{ "x", HALO_MENU_SLOT_X, MENU_BAR_SLOT_X_X0, MENU_BAR_SLOT_X_X1 },
	{ "y", HALO_MENU_SLOT_Y, MENU_BAR_SLOT_Y_X0, MENU_BAR_SLOT_Y_X1 },
	{ "b", HALO_MENU_SLOT_B, MENU_BAR_SLOT_B_X0, MENU_BAR_SLOT_B_X1 },
	{ "a", HALO_MENU_SLOT_A, MENU_BAR_SLOT_A_X0, MENU_BAR_SLOT_A_X1 },
};

static const struct
{
	const char *name;
	long scope;
} bar_scopes[] =
{
	{ "global", HALO_MENU_SCOPE_GLOBAL }, { "select", HALO_MENU_SCOPE_SELECT }, { "back", HALO_MENU_SCOPE_BACK },
};

static void read_bar(struct reader *reader, const XML_Char **attributes)
{
	const char *kind = NULL;
	struct attribute table[] = { { "kind", &kind } };

	read_attributes(reader, "bar", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && kind && strcmp(kind, "screen"))
		reader_error(reader, "a <bar>'s kind is \"screen\"");
}

/* one of the bar's widgets, made as a <widget> nested in the screen would be (attributes: name/value pairs) */
static void bar_widget_add(struct reader *reader, const XML_Char **attributes, long screen, long slot, long scope,
	long typing)
{
	struct halo_menus *menus = &reader->menus;

	read_widget(reader, attributes, screen);
	if (!reader->failed)
	{
		menus->widgets[menus->widget_count - 1].bar_slot = slot;
		menus->widgets[menus->widget_count - 1].bar_scope = scope;
		menus->widgets[menus->widget_count - 1].bar_typing = typing;
	}
}

/* an action's captions that change at run time (strings="EDIT|JOIN GAME"): a string list named for its caption,
which the engine's ui_widget_port_bar_caption picks from by the action's slot */
static void bar_captions_add(struct reader *reader, const char *name, const char *strings, const char *ids)
{
	const XML_Char *list[] = { "name", name, NULL };
	const char *text = strings, *id = ids;

	read_strings(reader, list);
	while (!reader->failed && text)
	{
		const char *text_end = strchr(text, '|'), *id_end = id ? strchr(id, '|') : NULL;
		char *piece = copy_length(text, text_end ? (size_t)(text_end - text) : strlen(text));
		char *piece_id = id ? copy_length(id, id_end ? (size_t)(id_end - id) : strlen(id)) : NULL;
		const XML_Char *string[] = { "text", piece, piece_id ? "id" : NULL, piece_id, NULL };

		read_string(reader, string, reader->menus.string_list_count - 1);
		free(piece);
		free(piece_id);
		text = text_end ? text_end + 1 : NULL;
		id = id_end ? id_end + 1 : NULL;
	}
}

static void read_action(struct reader *reader, const XML_Char **attributes, long screen)
{
	struct halo_menus *menus = &reader->menus;
	const char *slot = NULL, *scope = NULL, *text = NULL, *text_id = NULL, *run = NULL, *open = NULL, *focus = NULL;
	const char *strings = NULL, *strings_ids = NULL, *index = NULL, *while_typing = NULL, *size = NULL;
	struct attribute table[] =
	{
		{ "slot", &slot }, { "scope", &scope }, { "text", &text }, { "text_id", &text_id }, { "run", &run },
		{ "open", &open }, { "focus", &focus }, { "strings", &strings }, { "strings_ids", &strings_ids },
		{ "index", &index }, { "while_typing", &while_typing }, { "size", &size },
	};
	char glyph_name[256], caption_name[256], captions_name[256], bitmap[32], x[16], y[16], width[16], height[16];
	char caption_x[16], caption_width[16], caption_height[16];
	size_t slot_index, scope_index;
	long widget, does, typing = HALO_MENU_TYPING_KEY;

	read_attributes(reader, "action", attributes, table, sizeof(table) / sizeof(*table));
	if (reader->failed)
		return;
	for (slot_index = 0; slot && slot_index < sizeof(bar_slots) / sizeof(*bar_slots); slot_index++)
		if (!strcmp(slot, bar_slots[slot_index].name)) break;
	for (scope_index = 0; scope && scope_index < sizeof(bar_scopes) / sizeof(*bar_scopes); scope_index++)
		if (!strcmp(scope, bar_scopes[scope_index].name)) break;
	if (!slot || slot_index == sizeof(bar_slots) / sizeof(*bar_slots))
	{
		reader_error(reader, "an <action>'s slot is \"x\", \"y\", \"b\" or \"a\"");
		return;
	}
	if (!scope || scope_index == sizeof(bar_scopes) / sizeof(*bar_scopes))
	{
		reader_error(reader, "an <action>'s scope is \"global\", \"select\" or \"back\"");
		return;
	}
	if ((text != NULL) + (strings != NULL) != 1)
	{
		reader_error(reader, "an <action> has text, or strings for a caption that changes");
		return;
	}
	if (index && !strings)
	{
		reader_error(reader, "an <action>'s index picks one of its strings");
		return;
	}
	strings_ids = ids_usable(reader, "strings_ids", strings_ids, strings);
	if (while_typing && strcmp(while_typing, "pointer"))
	{
		reader_error(reader, "while_typing is \"pointer\" (the key is a letter then: a tap or a click runs it), or not given");
		return;
	}
	if (while_typing)
		typing = HALO_MENU_TYPING_POINTER;
	if (size && strcmp(size, "large") && strcmp(size, "small"))
	{
		reader_error(reader, "an <action>'s size is \"large\" (the default) or \"small\", for a caption too wide for its slot");
		return;
	}
	if (focus && strcmp(focus, "true"))
	{
		reader_error(reader, "focus is \"true\", or not given");
		return;
	}
	/* (run= with open= is one handler that runs, then opens: the open is skipped when the function fails) */
	does = (focus != NULL) + (run != NULL || open != NULL);
	if (does != 1)
	{
		reader_error(reader, "an <action> has focus=\"true\", or run= and open= (one or both)");
		return;
	}
	/* the focused widget takes A as its select and B as its back (ui_widget.c) */
	if (focus && bar_slots[slot_index].slot != HALO_MENU_SLOT_A && bar_slots[slot_index].slot != HALO_MENU_SLOT_B)
	{
		reader_error(reader, "focus=\"true\" is for the a and b slots");
		return;
	}
	for (widget = 0; widget < menus->widget_count; widget++)
	{
		if (menus->widgets[widget].parent == screen && menus->widgets[widget].bar_slot == bar_slots[slot_index].slot)
		{
			reader_error(reader, "a screen has one action for each slot");
			return;
		}
	}
	if (strlen(menus->widgets[screen].name) + sizeof("/bar/x_captions") > sizeof(glyph_name))
	{
		reader_error(reader, "the screen's name is too long for its bar");
		return;
	}
	snprintf(glyph_name, sizeof(glyph_name), "%s/bar/%s_butn", menus->widgets[screen].name, slot);
	snprintf(caption_name, sizeof(caption_name), "%s/bar/%s_caption", menus->widgets[screen].name, slot);
	snprintf(captions_name, sizeof(captions_name), "%s/bar/%s_captions", menus->widgets[screen].name, slot);
	snprintf(bitmap, sizeof(bitmap), "xbox/browser/%s_butn", slot);
	snprintf(x, sizeof(x), "%ld", bar_slots[slot_index].x0 + MENU_BAR_INSET);
	snprintf(y, sizeof(y), "%d", MENU_LEGEND_Y);
	snprintf(width, sizeof(width), "%d", MENU_BAR_GLYPH_WIDTH);
	snprintf(height, sizeof(height), "%d", MENU_BAR_GLYPH_HEIGHT);
	snprintf(caption_x, sizeof(caption_x), "%ld", bar_slots[slot_index].x0 + MENU_BAR_INSET + MENU_BAR_CAPTION_OFFSET);
	snprintf(caption_width, sizeof(caption_width), "%ld", bar_slots[slot_index].x1 - MENU_BAR_INSET -
		(bar_slots[slot_index].x0 + MENU_BAR_INSET + MENU_BAR_CAPTION_OFFSET));
	snprintf(caption_height, sizeof(caption_height), "%d", MENU_BAR_CAPTION_HEIGHT);
	{
		const XML_Char *glyph[] =
		{
			"name", glyph_name, "type", "container", "bitmap", bitmap, "width", width, "height", height,
			"x", x, "y", y, NULL,
		};
		const XML_Char *caption[] =
		{
			"name", caption_name, "type", "text", "font", size && !strcmp(size, "small") ? "ui\\small_ui" : "ui\\large_ui", "color", "#FF2896FF",
			"width", caption_width, "height", caption_height, "x", caption_x, "y", y,
			text ? "text" : "string_list", text ? text : captions_name,
			/* (text's catalog ID, or which of the strings shows first) */
			text ? (text_id ? "text_id" : NULL) : "string_index", text ? text_id : (index ? index : "0"), NULL,
		};

		if (strings)
			bar_captions_add(reader, captions_name, strings, strings_ids);
		if (!reader->failed)
			bar_widget_add(reader, glyph, screen, bar_slots[slot_index].slot, bar_scopes[scope_index].scope, typing);
		if (!reader->failed)
			bar_widget_add(reader, caption, screen, bar_slots[slot_index].slot, bar_scopes[scope_index].scope,
				typing);
	}
	if (!reader->failed && (run || open))
	{
		const XML_Char *handler[] = { "event", slot, run ? "run" : "open", run ? run : open,
			run && open ? "open" : NULL, open, NULL };

		read_handler(reader, handler, screen);
	}
}

static void read_conditional(struct reader *reader, const XML_Char **attributes, long owner)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_conditional conditional;
	long index = menus->conditional_count;
	const char *if_failed = NULL;
	struct attribute table[] = { { "widget", &conditional.widget }, { "if_failed", &if_failed } };

	memset(&conditional, 0, sizeof(conditional));
	conditional.next = HALO_MENU_NONE;
	conditional.file = reader->file;
	conditional.line = current_line(reader);
	read_attributes(reader, "conditional", attributes, table, sizeof(table) / sizeof(*table));
	if (if_failed && strcmp(if_failed, "true") && strcmp(if_failed, "false"))
		reader_error(reader, "if_failed is \"true\" or \"false\"");
	conditional.if_failed = if_failed && !strcmp(if_failed, "true");
	if (!reader->failed && !conditional.widget)
		reader_error(reader, "a <conditional> needs a widget");
	GROW(reader, menus->conditionals, index);
	menus->conditionals[index] = conditional;
	menus->conditional_count++;
	LIST_ADD(reader, owner, first_conditional, last_conditional, conditionals, index);
}

static void read_replace(struct reader *reader, const XML_Char **attributes, long owner)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_replace replace;
	long index = menus->replace_count;
	struct attribute table[] = { { "search", &replace.search }, { "function", &replace.function } };

	memset(&replace, 0, sizeof(replace));
	replace.next = HALO_MENU_NONE;
	replace.file = reader->file;
	replace.line = current_line(reader);
	read_attributes(reader, "replace", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && !replace.search)
		reader_error(reader, "a <replace> needs a search");
	GROW(reader, menus->replaces, index);
	menus->replaces[index] = replace;
	menus->replace_count++;
	LIST_ADD(reader, owner, first_replace, last_replace, replaces, index);
}

static void read_patch(struct reader *reader, const XML_Char **attributes)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_patch patch;
	struct attribute table[] =
	{
		{ "list", &patch.list }, { "screen", &patch.screen }, { "footer", NULL, &patch.footer, &patch.has_footer },
		{ "rows", &patch.rows }, { "tall_art", &patch.tall_art }, { "tall_top_art", &patch.tall_top_art },
		{ "row_kind", &patch.row_kind },
	};

	memset(&patch, 0, sizeof(patch));
	patch.first_row = menus->patch_row_count;
	patch.file = reader->file;
	patch.line = current_line(reader);
	read_attributes(reader, "patch", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && (!patch.list || !patch.screen))
		reader_error(reader, "a <patch> needs a list and its screen");
	else if (!reader->failed && (!strchr(patch.list, '\\') || !strchr(patch.screen, '\\')))
		reader_error(reader, "a <patch>'s list and screen are the map's (paths, with backslashes)");
	GROW(reader, menus->patches, menus->patch_count);
	menus->patches[menus->patch_count++] = patch;
}

static void read_title(struct reader *reader, const XML_Char **attributes)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_title title;
	struct attribute table[] = { { "widget", &title.widget }, { "strings", &title.strings } };

	memset(&title, 0, sizeof(title));
	title.file = reader->file;
	title.line = current_line(reader);
	read_attributes(reader, "title", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && (!title.widget || !title.strings))
		reader_error(reader, "a <title> needs a widget and its strings");
	GROW(reader, menus->titles, menus->title_count);
	menus->titles[menus->title_count++] = title;
}

static void read_back(struct reader *reader, const XML_Char **attributes)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_back_screen back;
	struct attribute table[] = { { "screen", &back.screen }, { "to", &back.to } };

	memset(&back, 0, sizeof(back));
	back.file = reader->file;
	back.line = current_line(reader);
	read_attributes(reader, "back", attributes, table, sizeof(table) / sizeof(*table));
	if (!reader->failed && (!back.screen || !back.to))
		reader_error(reader, "a <back> needs a screen and where its back action goes");
	else if (!reader->failed && strcmp(back.to, "game") && strcmp(back.to, "none"))
		reader_error(reader, "a <back>'s to is game or none");
	else if (!reader->failed)
		back.scope = !strcmp(back.to, "game") ? HALO_MENU_BACK_GAME : HALO_MENU_BACK_NONE;
	GROW(reader, menus->backs, menus->back_count);
	menus->backs[menus->back_count++] = back;
}

/* a picture: a frame of the description's own bitmap by its number, or
png: and a PNG's path in the menus folder.
port: bitmap: names an XML bitmap whose first frame is copied. */
static int picture_valid(const char *picture)
{
	if (!strncmp(picture, "bitmap:", 7))
		return path_inside_folder(picture + 7);
	if (!strncmp(picture, "png:", 4))
		return path_inside_folder(picture + 4);
	return *picture && strspn(picture, "0123456789") == strlen(picture) && strlen(picture) < 5;
}

static void read_patch_row(struct reader *reader, const char *element, const XML_Char **attributes, long kind,
	long owner)
{
	struct halo_menus *menus = &reader->menus;
	struct halo_menu_patch_row row;
	const char *text_id = NULL, *description_id = NULL, *help_ids = NULL;
	struct attribute table[] =
	{
		{ "text_id", &text_id }, { "description_id", &description_id }, { "help_ids", &help_ids },
		{ "after", &row.after }, { "before", &row.before }, { "child", &row.child }, { "model", &row.model },
		{ "name", &row.name }, { "text", &row.text }, { "run", &row.run }, { "open", &row.open },
		{ "created", &row.created }, { "description", &row.description }, { "picture", &row.picture },
		{ "pitch", NULL, &row.pitch, &row.has_pitch }, { "widget", &row.widget }, { "help", &row.help }, { "bitmap", &row.bitmap },
		{ "disabled_when", &row.disabled_when }, { "when", &row.disabled_when }, { "alternate", &row.alternate },
	};

	memset(&row, 0, sizeof(row));
	row.kind = kind;
	row.file = reader->file;
	row.line = current_line(reader);
	read_attributes(reader, element, attributes, table, sizeof(table) / sizeof(*table));
	if (reader->failed)
		return;
	if ((text_id && !row.text) || (description_id && !row.description))
		reader_error(reader, "text_id and description_id need text and description");
	help_ids = ids_usable(reader, "help_ids", help_ids, row.help);
	if (reader->failed)
		return;
	row.text = localize(text_id, row.text);
	row.description = localize(description_id, row.description);
	row.help = localize_list(help_ids, row.help);
	if (kind == HALO_MENU_PATCH_DISABLE)
	{
		if (!row.child || !row.disabled_when || row.after || row.before || row.model || row.name || row.text || row.run ||
			row.open || row.created || row.description || row.picture || row.widget || row.bitmap || row.help ||
			row.has_pitch)
			reader_error(reader, "a <disable> has only child, when and alternate");
		else if (!menu_disabled_when_flag(row.disabled_when))
			reader_error(reader, "when=\"%s\" is not " MENU_DISABLED_WORDS, row.disabled_when);
		GROW(reader, menus->patch_rows, menus->patch_row_count);
		menus->patch_rows[menus->patch_row_count++] = row;
		menus->patches[owner].row_count++;
		return;
	}
	if (row.alternate && !row.disabled_when)
		reader_error(reader, "alternate goes with disabled_when (or a <disable>'s when)");
	else if (row.disabled_when && (kind != HALO_MENU_PATCH_ROW || row.widget))
		reader_error(reader, "disabled_when is for a <row> that is a copy (a row the map has takes a <disable>)");
	else if (row.disabled_when && !menu_disabled_when_flag(row.disabled_when))
		reader_error(reader, "disabled_when=\"%s\" is not " MENU_DISABLED_WORDS, row.disabled_when);
	else if (kind == HALO_MENU_PATCH_ROW && (!row.after == !row.before || row.child))
		reader_error(reader, "a <row> is put after or before a row (one of them), and has no child");
	else if (kind != HALO_MENU_PATCH_ROW && (!row.child || row.after || row.before))
		reader_error(reader, "a <%s> names its row as child (and no after or before)", element);
	else if (kind == HALO_MENU_PATCH_REMOVE && (row.widget || row.model || row.name || row.text || row.run || row.open ||
		row.created || row.description || row.picture))
		reader_error(reader, "a <remove> has only child (and pitch)");
	else if (row.help && !row.widget)
		reader_error(reader, "help is for a <row widget=>");
	else if (row.bitmap && (row.widget || kind == HALO_MENU_PATCH_REMOVE))
		reader_error(reader, "bitmap is for a <row> or <replace> that is a copy");
	else if (row.widget && (kind != HALO_MENU_PATCH_ROW || !row.name || row.text || row.run || row.open ||
		row.created || row.model || row.description || row.picture))
		reader_error(reader, "a <row widget=> (one of our widgets as it is) takes only a name, its place and pitch");
	else if (kind != HALO_MENU_PATCH_REMOVE && !row.widget && (!row.name || !row.text || (!row.run && !row.open)))
		reader_error(reader, "a <%s> needs a name, its text, and run or open", element);
	else if (kind == HALO_MENU_PATCH_REPLACE && (row.description || row.picture || row.has_pitch))
		reader_error(reader, "a <replace> keeps its row's place, description and picture");
	else if (row.name && (strlen(row.name) > 31 || strpbrk(row.name, "\\/")))
		reader_error(reader, "a row's name is at most 31 characters, without slashes: %s", row.name);
	else if (row.picture && !picture_valid(row.picture))
		reader_error(reader, "picture needs a frame number, png: path, or bitmap: name: %s", row.picture);
	else if (row.has_pitch && row.pitch <= 0)
		reader_error(reader, "pitch is above 0");
	GROW(reader, menus->patch_rows, menus->patch_row_count);
	menus->patch_rows[menus->patch_row_count++] = row;
	menus->patches[owner].row_count++;
}

static void read_menus(struct reader *reader, const XML_Char **attributes)
{
	const char *root = NULL;
	struct attribute table[] = { { "root", &root } };

	read_attributes(reader, "menus", attributes, table, sizeof(table) / sizeof(*table));
	if (root)
		reader->menus.root = root;
}

static void XMLCALL element_start(void *data, const XML_Char *name, const XML_Char **attributes)
{
	struct reader *reader = data;
	enum element parent = reader->depth ? reader->elements[reader->depth - 1] : _element_none;
	long owner = reader->depth ? reader->owners[reader->depth - 1] : HALO_MENU_NONE;
	enum element element = _element_none;

	if (reader->failed)
		return;
	/* Both looks share several identical bitmap and string resources. Keep the first. */
	if (!reader->skipping && parent == _element_menus &&
		(!strcmp(name, "bitmap") || !strcmp(name, "strings")))
	{
		long attribute, index;
		for (attribute = 0; attributes[attribute]; attribute += 2)
		{
			if (strcmp(attributes[attribute], "name")) continue;
			if (!strcmp(name, "bitmap"))
			{
				for (index = 0; index < reader->menus.bitmap_count; index++)
					if (!strcmp(reader->menus.bitmaps[index].name, attributes[attribute + 1])) break;
				if (index < reader->menus.bitmap_count) { reader->skipping++; return; }
			}
			else
			{
				for (index = 0; index < reader->menus.string_list_count; index++)
					if (!strcmp(reader->menus.string_lists[index].name, attributes[attribute + 1])) break;
				if (index < reader->menus.string_list_count) { reader->skipping++; return; }
			}
		}
	}
	if (reader->skipping || !for_this_platform(reader, attributes))
	{
		reader->skipping++;
		return;
	}
	if (reader->depth == MAXIMUM_DEPTH)
	{
		reader_error(reader, "elements nested too deeply");
		return;
	}
	if (!strcmp(name, "menus") && parent == _element_none)
	{
		element = _element_menus;
		read_menus(reader, attributes);
	}
	else if (!strcmp(name, "bitmap") && parent == _element_menus)
	{
		element = _element_bitmap;
		read_bitmap(reader, attributes);
		owner = reader->menus.bitmap_count - 1;
	}
	else if (!strcmp(name, "frame") && parent == _element_bitmap)
	{
		element = _element_frame;
		read_frame(reader, attributes, owner);
	}
	else if (!strcmp(name, "strings") && parent == _element_menus)
	{
		element = _element_strings;
		read_strings(reader, attributes);
		owner = reader->menus.string_list_count - 1;
	}
	else if (!strcmp(name, "string") && parent == _element_strings)
	{
		element = _element_string;
		read_string(reader, attributes, owner);
	}
	else if (!strcmp(name, "title") && parent == _element_menus)
	{
		element = _element_title;
		read_title(reader, attributes);
	}
	else if (!strcmp(name, "back") && parent == _element_menus)
	{
		element = _element_back;
		read_back(reader, attributes);
	}
	else if (!strcmp(name, "patch") && parent == _element_menus)
	{
		element = _element_patch;
		read_patch(reader, attributes);
		owner = reader->menus.patch_count - 1;
	}
	else if (parent == _element_patch)
	{
		/* (in the order of halo_menus.h's HALO_MENU_PATCH_ kinds) */
		static const char *const kinds[] = { "row", "remove", "replace", "disable" };
		long kind;

		for (kind = 0; kind < 4; kind++)
		{
			if (!strcmp(name, kinds[kind]))
			{
				element = _element_patch_row;
				read_patch_row(reader, name, attributes, kind, owner);
				break;
			}
		}
	}
	else if (!strcmp(name, "widget") && (parent == _element_menus || parent == _element_widget))
	{
		element = _element_widget;
		read_widget(reader, attributes, parent == _element_widget ? owner : HALO_MENU_NONE);
		owner = reader->menus.widget_count - 1;
	}
	else if (parent == _element_widget)
	{
		if (!strcmp(name, "child"))
		{
			element = _element_child;
			read_child(reader, attributes, owner);
		}
		else if (!strcmp(name, "on"))
		{
			element = _element_on;
			read_handler(reader, attributes, owner);
		}
		else if (!strcmp(name, "data"))
		{
			element = _element_data;
			read_input(reader, attributes, owner);
		}
		else if (!strcmp(name, "conditional"))
		{
			element = _element_conditional;
			read_conditional(reader, attributes, owner);
		}
		else if (!strcmp(name, "replace"))
		{
			element = _element_replace;
			read_replace(reader, attributes, owner);
		}
		else if (!strcmp(name, "bar"))
		{
			element = _element_bar;
			read_bar(reader, attributes);
		}
	}
	else if (!strcmp(name, "action") && parent == _element_bar)
	{
		element = _element_action;
		read_action(reader, attributes, owner);
	}
	if (element == _element_none)
	{
		reader_error(reader, "<%s> cannot be here", name);
		return;
	}
	reader->elements[reader->depth] = element;
	reader->owners[reader->depth] = owner;
	reader->depth++;
}

static void XMLCALL element_end(void *data, const XML_Char *name)
{
	struct reader *reader = data;

	(void)name;
	if (reader->skipping)
		reader->skipping--;
	else if (reader->depth)
		reader->depth--;
}

static void XMLCALL text(void *data, const XML_Char *characters, int length)
{
	struct reader *reader = data;
	int index;

	if (reader->failed || reader->skipping)
		return;
	for (index = 0; index < length; index++)
	{
		if (!strchr(" \t\r\n", characters[index]))
		{
			reader_error(reader, "text belongs in an attribute (text=\"...\")");
			return;
		}
	}
}

static int read_file(struct reader *reader, const struct menu_file *file)
{
	reader->file = file->path;
	reader->depth = 0;
	reader->skipping = 0;
	reader->parser = XML_ParserCreate("UTF-8");
	if (!reader->parser)
	{
		platform_log("menus: %s: no XML parser (out of memory)", file->path);
		reader->failed = 1;
		return 0;
	}
	XML_SetUserData(reader->parser, reader);
	XML_SetElementHandler(reader->parser, element_start, element_end);
	XML_SetCharacterDataHandler(reader->parser, text);
	if (XML_Parse(reader->parser, (const char *)file->data, (int)file->size, XML_TRUE) == XML_STATUS_ERROR &&
		!reader->failed)
	{
		platform_log("menus: %s:%lu:%lu: %s", file->path, (unsigned long)XML_GetCurrentLineNumber(reader->parser),
			(unsigned long)XML_GetCurrentColumnNumber(reader->parser),
			XML_ErrorString(XML_GetErrorCode(reader->parser)));
		reader->failed = 1;
	}
	XML_ParserFree(reader->parser);
	return !reader->failed;
}

/* ---------- public code */

struct halo_menus const *halo_menus_load(void)
{
	static int read;
	static struct halo_menus menus;
	static int succeeded;
	struct reader reader;
	long index;

	if (read)
		return succeeded ? &menus : NULL;
	read = 1;
	if (!menu_language_explicit)
		language_select(config_string("debug.language"), NULL, 0);
	files_gather();
	memset(&reader, 0, sizeof(reader));
	for (index = 0; index < file_count && !reader.failed; index++)
	{
		size_t length = strlen(files[index].path);

		if (length <= 4 || strcmp(files[index].path + length - 4, ".xml")) continue;
		read_file(&reader, &files[index]);
	}
	free(reader.last_child);
	free(reader.last_handler);
	free(reader.last_input);
	free(reader.last_conditional);
	free(reader.last_replace);
	if (reader.failed || (!reader.menus.widget_count && !reader.menus.patch_count))
	{
		if (reader.failed)
			platform_log("menus: the files have a problem; using the game's own menus");
		return NULL;
	}
	if (!reader.menus.root)
		reader.menus.root = "main_menu";
	menus = reader.menus;
	succeeded = 1;
	return &menus;
}

long halo_menus_utf16(char const *utf8, unsigned short *out, long capacity)
{
	const unsigned char *in = (const unsigned char *)utf8;
	long count = 0;

	while (*in && count < capacity - 1)
	{
		unsigned long code = *in++;

		if (code == '\\' && *in == 'n')
		{
			in++;
			if (count + 2 >= capacity)
				break;
			out[count++] = '\r';
			out[count++] = '\n';
			continue;
		}
		if (code >= 0xC0)
		{
			int more = code >= 0xF0 ? 3 : code >= 0xE0 ? 2 : 1;

			code &= 0x3F >> more;
			while (more-- && (*in & 0xC0) == 0x80)
				code = (code << 6) | (*in++ & 0x3F);
		}
		/* (beyond the 16-bit characters: the game's fonts have none) */
		out[count++] = code < 0x10000 ? (unsigned short)code : '?';
	}
	out[count++] = 0;
	return count;
}

void halo_menus_log(char const *file, long line, char const *message, char const *detail)
{
	platform_log("menus: %s:%ld: %s%s%s", file ? file : "?", line, message, detail ? " " : "", detail ? detail : "");
}

/* ---------- the player's cache of the map's pictures (halo_menus.h) */

int posix_make_directory(const char *path);

int halo_menus_cache_exists(char const *path)
{
	char full[1200];
	FILE *file;

	if (!path_inside_folder(path))
		return 0;
	snprintf(full, sizeof(full), "%s/%s", folder, path);
	file = fopen(full, "rb");
	if (file)
		fclose(file);
	return file != NULL;
}

static unsigned long crc_of(unsigned char const *bytes, size_t count, unsigned long crc)
{
	size_t index;
	int bit;

	crc = ~crc & 0xffffffffUL;
	for (index = 0; index < count; index++)
	{
		crc ^= bytes[index];
		for (bit = 0; bit < 8; bit++)
			crc = (crc >> 1) ^ (0xedb88320UL & (0UL - (crc & 1)));
	}
	return ~crc & 0xffffffffUL;
}

static void put_long(unsigned char *at, unsigned long value)
{
	at[0] = (unsigned char)(value >> 24);
	at[1] = (unsigned char)(value >> 16);
	at[2] = (unsigned char)(value >> 8);
	at[3] = (unsigned char)value;
}

/* a chunk of a PNG: length, type, data and the CRC of type and data; 0 on a write error */
static int png_chunk(FILE *file, char const *type, unsigned char const *data, size_t size)
{
	unsigned char word[4];
	unsigned long crc;

	put_long(word, (unsigned long)size);
	if (fwrite(word, 1, 4, file) != 4 || fwrite(type, 1, 4, file) != 4 || (size && fwrite(data, 1, size, file) != size))
		return 0;
	crc = crc_of((unsigned char const *)type, 4, 0);
	crc = crc_of(data, size, crc);
	put_long(word, crc);
	return fwrite(word, 1, 4, file) == 4;
}

/* 8-bit RGBA, with its rows in stored (uncompressed) deflate blocks: no compressor is needed to write one, and the
file is made once */
/* the file's first size bytes (a small note kept beside a picture), the number read; 0 if there is none */
size_t halo_menus_cache_read(char const *path, char *bytes, size_t size)
{
	char full[1200];
	FILE *file;
	size_t count;

	if (!path_inside_folder(path))
		return 0;
	snprintf(full, sizeof(full), "%s/%s", folder, path);
	file = fopen(full, "rb");
	if (!file)
		return 0;
	count = fread(bytes, 1, size, file);
	fclose(file);
	return count;
}

int halo_menus_cache_write_note(char const *path, char const *text)
{
	char full[1200];
	FILE *file;
	int ok;

	if (!path_inside_folder(path))
		return 0;
	snprintf(full, sizeof(full), "%s/%s", folder, path);
	file = fopen(full, "wb");
	if (!file)
		return 0;
	ok = fwrite(text, 1, strlen(text), file) == strlen(text);
	return fclose(file) == 0 && ok;
}

int halo_menus_cache_write_png(char const *path, unsigned char const *rgba, unsigned long width, unsigned long height)
{
	char full[1200], temporary[1210];
	unsigned long row_bytes = width * 4 + 1, raw_size = row_bytes * height, offset, row;
	unsigned char *raw, *deflated, header[13];
	size_t deflated_size = 0, at;
	unsigned long low = 1, high = 0;
	FILE *file;
	int ok;

	if (!path_inside_folder(path) || !width || !height || width > 4096 || height > 4096)
		return 0;
	raw = malloc(raw_size);
	deflated = malloc(raw_size + (raw_size / 65535 + 1) * 5 + 6);
	if (!raw || !deflated)
	{
		free(raw);
		free(deflated);
		return 0;
	}
	for (row = 0; row < height; row++)
	{
		raw[row * row_bytes] = 0;
		memcpy(raw + row * row_bytes + 1, rgba + row * width * 4, width * 4);
	}
	deflated[deflated_size++] = 0x78;
	deflated[deflated_size++] = 0x01;
	for (offset = 0; offset < raw_size;)
	{
		unsigned long count = raw_size - offset > 65535 ? 65535 : raw_size - offset;

		deflated[deflated_size++] = offset + count >= raw_size;
		deflated[deflated_size++] = (unsigned char)count;
		deflated[deflated_size++] = (unsigned char)(count >> 8);
		deflated[deflated_size++] = (unsigned char)~count;
		deflated[deflated_size++] = (unsigned char)(~count >> 8);
		memcpy(deflated + deflated_size, raw + offset, count);
		deflated_size += count;
		offset += count;
	}
	for (at = 0; at < raw_size; at++)
	{
		low = (low + raw[at]) % 65521;
		high = (high + low) % 65521;
	}
	put_long(deflated + deflated_size, (high << 16) | low);
	deflated_size += 4;
	/* (the menus folder and the folders of the path, one by one, then the file beside its own name until it is whole) */
	{
		char *slash;

		posix_make_directory(folder);
		snprintf(full, sizeof(full), "%s/%s", folder, path);
		for (slash = full + strlen(folder) + 1; (slash = strchr(slash, '/')) != NULL; slash++)
		{
			*slash = 0;
			posix_make_directory(full);
			*slash = '/';
		}
	}
	snprintf(temporary, sizeof(temporary), "%s.part", full);
	file = fopen(temporary, "wb");
	ok = file != NULL;
	if (ok)
	{
		put_long(header, width);
		put_long(header + 4, height);
		header[8] = 8;
		header[9] = 6;
		header[10] = header[11] = header[12] = 0;
		ok = fwrite("\x89PNG\r\n\x1a\n", 1, 8, file) == 8 && png_chunk(file, "IHDR", header, sizeof(header)) &&
			png_chunk(file, "IDAT", deflated, deflated_size) && png_chunk(file, "IEND", NULL, 0);
		ok = fclose(file) == 0 && ok;
		if (ok)
		{
			/* (a picture saved again, from its upscaled version: the old file goes first where rename does not replace) */
			remove(full);
			ok = rename(temporary, full) == 0;
		}
		if (!ok)
			remove(temporary);
	}
	free(raw);
	free(deflated);
	if (!ok)
		platform_log("menus: could not write %s", full);
	return ok;
}

/* ---------- art */

static struct
{
	unsigned long data;
	char *png;
	unsigned int texture;
	unsigned long levels;
	int failed;
} art[MAXIMUM_ART];
static long art_count;
static unsigned long art_generation;

unsigned long menu_art_generation(void)
{
	return art_generation;
}

void halo_menus_art_register(void const *texture, char const *png)
{
	unsigned long data = ((const unsigned long *)texture)[1];
	long index;

	for (index = 0; index < art_count; index++)
	{
		if (art[index].data == data)
			break;
	}
	if (index == art_count)
	{
		if (art_count == MAXIMUM_ART)
		{
			platform_log("menus: more than %d bitmaps; %s is not drawn", MAXIMUM_ART, png);
			return;
		}
		art_count++;
	}
	else if (art[index].png && !strcmp(art[index].png, png))
	{
		return;
	}
	else
	{
		free(art[index].png);
		if (art[index].texture)
			gpu_texture_destroy(art[index].texture);
	}
	art_generation++;
	memset(&art[index], 0, sizeof(art[index]));
	art[index].data = data;
	art[index].png = strdup(png);
}

void halo_menus_art_forget(void)
{
	long index;

	art_generation++;

	for (index = 0; index < art_count; index++)
	{
		free(art[index].png);
		if (art[index].texture)
			gpu_texture_destroy(art[index].texture);
	}
	art_count = 0;
}

/* the first of a picture's files that can be drawn: art[].png is one path, or paths separated by | (a frame's
cache, then its png), each in the menus folder or embedded; 0 for none, which draws nothing */
static unsigned int art_first_texture(long index, unsigned long *levels)
{
	char const *path = art[index].png;

	while (*path)
	{
		size_t length = strcspn(path, "|");
		char candidate[256];

		if (length && length < sizeof(candidate))
		{
			unsigned long size = 0;
			const unsigned char *png;
			unsigned int texture;

			memcpy(candidate, path, length);
			candidate[length] = 0;
			png = file_data(candidate, &size);
			texture = png ? hud_hires_png_texture(png, size, levels) : 0;
			if (texture)
				return texture;
			if (png)
				platform_log("menus: could not draw %s", candidate);
		}
		path += length;
		if (*path == '|')
			path++;
	}
	return 0;
}

unsigned int menu_art_texture(unsigned long data, unsigned long *levels)
{
	long index;


	for (index = 0; index < art_count; index++)
	{
		if (art[index].data == data)
			break;
	}
	/* (no png: out of memory registering it) */
	if (index == art_count || art[index].failed || !art[index].png)
		return 0;
	if (!art[index].texture)
	{
		art[index].texture = art_first_texture(index, &art[index].levels);
		if (!art[index].texture)
		{
			platform_log("menus: could not draw %s", art[index].png);
			art[index].failed = 1;
			return 0;
		}
	}
	*levels = art[index].levels;
	return art[index].texture;
}

int menu_art_pixels(unsigned long data, unsigned char **bgra, unsigned long *width, unsigned long *height,
	int *hand_made)
{
	long index;
	char const *path;

	for (index = 0; index < art_count; index++)
	{
		if (art[index].data == data)
			break;
	}
	if (index == art_count || !art[index].png)
		return 0;
	/* (the first of its files that can be read, as art_first_texture) */
	for (path = art[index].png; *path;)
	{
		size_t length = strcspn(path, "|");
		char candidate[256];

		if (length && length < sizeof(candidate))
		{
			unsigned long size = 0;
			const unsigned char *png;

			memcpy(candidate, path, length);
			candidate[length] = 0;
			png = file_data(candidate, &size);
			*bgra = png ? hud_hires_png_pixels(png, size, width, height) : NULL;
			if (*bgra)
			{
				/* (the menus' cache holds the player's pictures saved from
				ui.map: halo_menus_art_extract) */
				*hand_made = strncmp(candidate, "cache/", 6) != 0;
				return 1;
			}
		}
		path += length;
		if (*path == '|')
			path++;
	}
	return 0;
}
