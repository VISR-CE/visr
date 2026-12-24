/*
MAP_SHARE_PARTS.C (test)

The part files of downloads stopped in earlier runs (port/linux/game/map_share.c, part_files_clean): deleted once they
are old, or too large together, the oldest first; never one written lately, one a download of this run may use, or a
file that is not a download's. tools/test_map_share_parts.py takes the constants and structures (config.inc) and the
code (under_test.inc).
*/

#include "harness.h"

#include <strings.h>

typedef unsigned short word;

#define CUSTOM_EDITION_LEVEL_NAME_PREFIX "custom_maps\\"
#define CUSTOM_EDITION_MAXIMUM_LEVEL_NAME_LENGTH 63

#include "config.inc"

#define csmemcpy(destination, source, size) memcpy(destination, source, size)
#define csstrcmp(first, second) strcmp(first, second)
#define _strnicmp(first, second, count) strncasecmp(first, second, count)
#define csstrlen(string) strlen(string)
#define csprintf sprintf
#define _error_silent 0
#define error(level, ...) ((void)0)
#define CUSTOM_EDITION_MAP_DIRECTORY "d:\\custom_maps\\"
#define FILE_ATTRIBUTE_DIRECTORY 0x10
#define INVALID_HANDLE_VALUE ((HANDLE)-1)

/* the fake world: custom_maps' files, and a clock */
typedef void *HANDLE;
typedef struct
{
	unsigned int dwFileAttributes;
	struct { unsigned int dwLowDateTime, dwHighDateTime; } ftLastWriteTime;
	unsigned int nFileSizeHigh, nFileSizeLow;
	char cFileName[260];
} WIN32_FIND_DATAA;

struct fake_file
{
	char name[260];
	long long age;
	unsigned long long size;
	boolean directory;
	boolean stuck;
};

#define NOW 1800000000LL
#define DAY (24LL * 60 * 60)
#define MEGABYTE 0x100000ULL
#define time(timer) NOW

static struct fake_file fake_files[16];
static int fake_count;
static int fake_position;
static int fake_open;
static int fake_scans;
static struct map_share_globals map_share_globals;

static int FindNextFileA(HANDLE find, WIN32_FIND_DATAA *data)
{
	(void)find;
	while (fake_position < fake_count)
	{
		struct fake_file const *file = &fake_files[fake_position++];
		size_t length = strlen(file->name);
		unsigned long long written = (unsigned long long)(NOW - file->age + 11644473600LL) * 10000000ULL;

		if (length < 5 || strcasecmp(file->name + length - 5, ".part"))
			continue;
		memset(data, 0, sizeof(*data));
		data->dwFileAttributes = file->directory ? FILE_ATTRIBUTE_DIRECTORY : 0;
		data->ftLastWriteTime.dwLowDateTime = (unsigned int)written;
		data->ftLastWriteTime.dwHighDateTime = (unsigned int)(written >> 32);
		data->nFileSizeLow = (unsigned int)file->size;
		data->nFileSizeHigh = (unsigned int)(file->size >> 32);
		strcpy(data->cFileName, file->name);
		return 1;
	}
	return 0;
}

static HANDLE FindFirstFileA(char const *pattern, WIN32_FIND_DATAA *data)
{
	CHECK(!strcmp(pattern, CUSTOM_EDITION_MAP_DIRECTORY "*.part"), "looked for %s", pattern);
	fake_scans++;
	fake_position = 0;
	if (!FindNextFileA(NULL, data))
		return INVALID_HANDLE_VALUE;
	fake_open++;
	return (HANDLE)fake_files;
}

static void CloseHandle(HANDLE find)
{
	(void)find;
	fake_open--;
}

static int DeleteFileA(char const *path)
{
	size_t folder = strlen(CUSTOM_EDITION_MAP_DIRECTORY);
	int index;

	CHECK(!strncmp(path, CUSTOM_EDITION_MAP_DIRECTORY, folder), "deleted %s, outside custom_maps", path);
	for (index = 0; index < fake_count; index++)
	{
		if (!strcmp(fake_files[index].name, path + folder))
		{
			if (fake_files[index].stuck)
				return 0;
			fake_files[index] = fake_files[--fake_count];
			return 1;
		}
	}
	CHECK(FALSE, "deleted %s, which is not there", path);
	return 0;
}

#include "under_test.inc"

static struct fake_file *put(char const *name, long long age, unsigned long long size)
{
	struct fake_file *file = &fake_files[fake_count++];

	memset(file, 0, sizeof(*file));
	strcpy(file->name, name);
	file->age = age;
	file->size = size;
	return file;
}

static boolean there(char const *name)
{
	int index;

	for (index = 0; index < fake_count; index++)
	{
		if (!strcmp(fake_files[index].name, name))
			return TRUE;
	}
	return FALSE;
}

int main(int argc, char **argv)
{
	char const *case_name = argc > 1 ? argv[1] : "";

	/* old ones go, whatever their size; one that may be taken up again stays */
	CASE("old")
	{
		put("hugeass.map.part", 15 * DAY, 5 * MEGABYTE);
		put("bitmaps.map.part", 400 * DAY, 300 * MEGABYTE);
		put("yoyorast.map.part", 13 * DAY, 90 * MEGABYTE);
		put("coldsnap_0e2b3ee4.map.part", 0, 90 * MEGABYTE);
		part_files_clean();
		CHECK(!there("hugeass.map.part") && !there("bitmaps.map.part"), "an old part file was left");
		CHECK(there("yoyorast.map.part") && there("coldsnap_0e2b3ee4.map.part"), "a part file of use was deleted");
		CHECK(!fake_open, "a search was left open");
		return 0;
	}
	/* files that are not a download's, however old and large */
	CASE("others")
	{
		static char const *const names[] =
		{
			"hugeass.map", "holiday.zip.part", "notes.part", ".map.part", "Hugeass.MAP.PART", ".hidden.map.part",
			"caf\xC3\xA9.map.part", "hugeass.map.part.txt",
		};
		int index;

		for (index = 0; index < (int)(sizeof(names) / sizeof(names[0])); index++)
			put(names[index], 900 * DAY, 2000 * MEGABYTE);
		put("folder.map.part", 900 * DAY, 0)->directory = TRUE;
		part_files_clean();
		CHECK(fake_count == (int)(sizeof(names) / sizeof(names[0])) + 1, "a file that is not a download's was deleted");
		return 0;
	}
	/* together larger than the bound: the oldest go until they are not, and the last always stays */
	CASE("bounded")
	{
		put("second.map.part", 5 * DAY, 500 * MEGABYTE);
		put("newest.map.part", 1 * DAY, 768 * MEGABYTE);
		put("oldest.map.part", 9 * DAY, 100 * MEGABYTE);
		put("third.map.part", 3 * DAY, 200 * MEGABYTE);
		part_files_clean();
		CHECK(!there("oldest.map.part") && !there("second.map.part"), "the oldest was not deleted first");
		CHECK(there("third.map.part") && there("newest.map.part"), "more was deleted than the bound asks");
		return 0;
	}
	/* one written within the hour (another copy of the game's download) stays, whatever there is; so does one of a
	clock that was ahead */
	CASE("in-use")
	{
		put("busy.map.part", 60, 768 * MEGABYTE);
		put("ahead.map.part", -30 * DAY, 700 * MEGABYTE);
		put("idle.map.part", 2 * 60 * 60, 10 * MEGABYTE);
		part_files_clean();
		CHECK(there("busy.map.part") && there("ahead.map.part"), "a part file in use was deleted");
		CHECK(!there("idle.map.part"), "the one that could go was not deleted");
		return 0;
	}
	/* once a run, and not with a download there */
	CASE("once")
	{
		map_share_globals.download.state = _download_transferring;
		put("hugeass.map.part", 15 * DAY, 5 * MEGABYTE);
		part_files_clean();
		CHECK(there("hugeass.map.part") && !fake_scans, "part files were deleted while a download was there");
		map_share_globals.download.state = _download_none;
		part_files_clean();
		CHECK(!there("hugeass.map.part"), "an old part file was left");
		put("hugeass.map.part", 15 * DAY, 5 * MEGABYTE);
		part_files_clean();
		CHECK(there("hugeass.map.part"), "this run's part file was deleted");
		return 0;
	}
	/* one that cannot be deleted does not hold the game */
	CASE("stuck")
	{
		put("hugeass.map.part", 15 * DAY, 5 * MEGABYTE)->stuck = TRUE;
		part_files_clean();
		CHECK(there("hugeass.map.part") && fake_scans == 1, "looked %d times", fake_scans);
		return 0;
	}
	fprintf(stderr, "unknown case: %s\n", case_name);
	return 2;
}
