/* How much a disc image may make an import write, for both readers of one (port/runtime/xiso.c for the Apple builds,
port/linux/src/xiso.c for the others). An image's directory only names places in the image, so any number of names may
point at the same bytes: without a bound, an image of a megabyte fills the disk.

Two files on the same bytes are not wrong in themselves: an image rebuilt to store identical files once has them. So the
bytes the image really holds may each be written once, whatever the files are called, and beyond that only as much as the
game's own files (the maps of stock_maps.h, the intro and the credits) take, up to IMPORT_LIMITS_REPEATED. Header-only
and standalone, like stock_maps.h. */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include "stock_maps.h"

enum
{
	/* files copied out of one image. A retail disc has 24 maps; a dual-layer disc filled with maps the size of the
	smallest of them holds about 600 */
	IMPORT_LIMITS_FILES = 1024,
};
/* the retail disc's maps, intro and credits together are 2.1 GB (1.9 GiB) */
#define IMPORT_LIMITS_REPEATED ((uint64_t)2 << 30)

struct import_limits_file
{
	uint64_t start, size;	/* the file's bytes in the image */
	int game_file;	/* import_limits_game_file of its name */
};

/* whether a name (in any case) is one of the game's own files */
static inline int import_limits_game_file(const char *name, size_t length)
{
	static const char *const movies[] = { "intro.bik", "credits.bik" };
	size_t index, position;

	if (length > 4 && name[length - 4] == '.' && (name[length - 3] | 32) == 'm' && (name[length - 2] | 32) == 'a' &&
		(name[length - 1] | 32) == 'p')
		return stock_map_named(name, length - 4) != NULL;
	for (index = 0; index < sizeof(movies) / sizeof(movies[0]); index++)
	{
		for (position = 0; position < length && movies[index][position]; position++)
			if ((name[position] | 32) != (movies[index][position] | 32))
				break;
		if (position == length && !movies[index][position])
			return 1;
	}
	return 0;
}

static inline int import_limits_compare(const void *a, const void *b)
{
	const struct import_limits_file *x = (const struct import_limits_file *)a;
	const struct import_limits_file *y = (const struct import_limits_file *)b;

	return x->start < y->start ? -1 : x->start > y->start;
}

/* whether the files' bytes may all be written; `total` (which may be NULL) is how many they are. Sorts the files. The
caller has checked their number against IMPORT_LIMITS_FILES, and each against the image's size */
static inline int import_limits_allow(struct import_limits_file *files, size_t count, uint64_t *total)
{
	uint64_t written = 0, held = 0, game = 0, reached = 0;
	size_t index;

	if (count > 1)
		qsort(files, count, sizeof(*files), import_limits_compare);
	for (index = 0; index < count; index++)
	{
		uint64_t start = files[index].start, end = start + files[index].size;

		written += files[index].size;
		if (files[index].game_file)
			game += files[index].size;
		if (start < reached)
			start = reached;
		if (end > start)
		{
			held += end - start;
			reached = end;
		}
	}
	if (total)
		*total = written;
	if (game > IMPORT_LIMITS_REPEATED)
		game = IMPORT_LIMITS_REPEATED;
	return written - held <= game;
}
