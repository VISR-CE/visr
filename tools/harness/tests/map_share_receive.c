/*
MAP_SHARE_RECEIVE.C (test)

What a map received from another machine may be called (port/linux/game/map_share.c, map_share_files.c,
map_share_policy.c): the names of the game's own files stay the game's. The real code decides the name when a download
begins (map_share_download_begin), when the host's offer comes (download_offered) and when a map named for its hash is
given its name back (naming_finish, on real files in a folder of the test's). tools/test_map_share_receive.py takes
the constants and structures (config.inc) and the code (under_test.inc).
*/

#include "harness.h"

#include <stdint.h>
#include <strings.h>
#include <unistd.h>

#include "cache_file_formats.h"
#include "../../../port/linux/include/halo_player_text.h"
#include "map_share_policy.h"

typedef unsigned short word;

#define CUSTOM_EDITION_LEVEL_NAME_PREFIX "custom_maps\\"
#define CUSTOM_EDITION_MAXIMUM_LEVEL_NAME_LENGTH 63

#include "config.inc"

#define csmemset(destination, value, size) memset(destination, value, size)
#define csmemcpy(destination, source, size) memcpy(destination, source, size)
#define csstrcmp(first, second) strcmp(first, second)
#define csstrcpy(destination, source) strcpy(destination, source)
#define csstrncpy(destination, source, count) strncpy(destination, source, count)
#define csstrcasecmp(first, second) strcasecmp(first, second)
#define _strnicmp(first, second, count) strncasecmp(first, second, count)
#define csstrlen(string) strlen(string)
#define csprintf sprintf
#define _error_silent 0
#define error(level, ...) ((void)0)

/* the fake world: custom_maps is the folder the test runs in, and what the code under test did */
#define CUSTOM_EDITION_MAP_DIRECTORY "./"

typedef struct { unsigned long LowPart, HighPart; } ULARGE_INTEGER;

static struct map_share_globals map_share_globals;
static struct map_share_files_globals map_share_files_globals;
static byte fake_wanted;
static int fake_asked;
static char const *fake_failed;
static int fake_looked_again;

#define config_boolean(name) 1
#define map_share_host() 0
#define global_network_game_client_get() 1
#define halo_custom_edition_tag_cache() 1
#define custom_edition_level_name(level_name) (!strncasecmp(level_name, "custom_maps\\", 12))
#define custom_edition_cache_loaded_path() NULL
#define custom_edition_maps_look_again() (fake_looked_again++)
#define files_wanted(level_name, version) fake_wanted
#define download_ask() (fake_asked++)
#define download_end(keep) ((void)(map_share_globals.download.state = _download_none))
#define system_milliseconds() 1000UL
#define map_share_map_hash_remember(path, hash) ((void)(hash))
#define GetFileAttributesA(path) (access(path, F_OK) ? (unsigned long)-1 : 0UL)
#define GetDiskFreeSpaceExA(folder, available, total, free_bytes) ((void)(available), 0)
#define MoveFileA(from, to) (access(to, F_OK) && !rename(from, to))

static void download_fail(char const *reason)
{
	fake_failed = reason;
	map_share_globals.download.state = _download_failed;
}

static char const *tag_name_strip_path(char const *name)
{
	char const *slash = strrchr(name, '\\');

	return slash ? slash + 1 : name;
}

#include "under_test.inc"

/* the resource maps' names, as they are, in other cases, with what a file system may drop at the end, and as they are
once a hash, or two, at the end is taken off */
static char const *const reserved_names[] =
{
	"bitmaps", "sounds", "loc", "BITMAPS", "Sounds", "LoC", "bitmaps_0e2b3ee4", "SOUNDS_00000000", "loc_ffffffff",
	"loc_0e2b3ee4_0e2b3ee4", "bitmaps_0e2b3ee4_0e2b3ee4_0e2b3ee4", "bitmaps ", "bitmaps.", "sounds. .", "bitmaps._0e2b3ee4",
	"loc _0e2b3ee4", " bitmaps", "./bitmaps", "..\\maps\\bitmaps", "x/../loc", "d:bitmaps", "bitmaps\t",
	/* a letter a file system may fold with an ASCII one (long s, the Kelvin sign's kind, full width, a combining mark,
	nothing at all), in UTF-8, and a high byte */
	"\xC5\xBFounds", "bitmap\xC5\xBF", "\xEF\xBD\x82itmaps", "loc\xCC\x80", "bitmaps\xE2\x80\x8B", "loc\xA0",
};
static char const *const own_names[] =
{
	"hugeass", "bitmaps2", "my_bitmaps", "soundscape", "loch_ness", "local", "bitmaps_0e2b3ee", "bitmaps_v2", "loc_0E2B3EE4",
	"sounds_of_war_0e2b3ee4", "Elite_Alpha_Siege (v2).final",
};
/* the game's own maps: a community map may be shared under one of these names, but not kept under it alone */
static char const *const stock_names[] = { "bloodgulch", "BloodGulch", "a30", "ui", "deathisland", "wizard" };

#define LEVEL "custom_maps\\"

/* whether a download of a level begins, for files wanted */
static boolean begins(char const *name, byte wanted)
{
	char level[128];

	memset(&map_share_globals, 0, sizeof(map_share_globals));
	fake_wanted = wanted;
	fake_asked = 0;
	fake_failed = NULL;
	snprintf(level, sizeof(level), LEVEL "%s", name);
	if (!map_share_download_begin(level, 0x0e2b3ee4UL, "missing"))
	{
		CHECK(!fake_asked && map_share_globals.download.state == _download_none, "\"%s\" was refused, yet asked for", name);
		return FALSE;
	}
	CHECK(fake_asked == 1, "the host was not asked for \"%s\"", name);
	return TRUE;
}

/* the path the download begun puts the map at, once offered */
static char const *offered_path(void)
{
	struct distributed_map_share_offer offer;
	struct distributed_map_share_offer_file file;

	memset(&offer, 0, sizeof(offer));
	memset(&file, 0, sizeof(file));
	strcpy(offer.level_name, map_share_globals.download.level_name);
	offer.result = _offer_ok;
	offer.file_count = 1;
	file.kind = _map_share_file_map;
	file.size = 1000;
	file.hash[0] = 0x0e;
	file.hash[1] = 0x2b;
	file.hash[2] = 0x3e;
	file.hash[3] = 0xe4;
	download_offered(&offer, &file);
	CHECK(!fake_failed && map_share_globals.download.state == _download_transferring, "the offer was refused: %s",
		fake_failed ? fake_failed : "");
	free(map_share_globals.download.files[0].have);
	free(map_share_globals.download.files[0].asked);
	return map_share_globals.download.files[0].final_path;
}

static void file_make(char const *path)
{
	FILE *stream = fopen(path, "wb");

	CHECK(stream, "cannot make %s", path);
	fclose(stream);
}

/* a map file <name>_0e2b3ee4.map, hashed to those digits, given its name back or not */
static boolean named_back(char const *name)
{
	struct naming naming;
	struct hash_job job;
	char from[128];
	char to[128];
	boolean renamed;

	memset(&naming, 0, sizeof(naming));
	memset(&job, 0, sizeof(job));
	job.hash[0] = 0x0e;
	job.hash[1] = 0x2b;
	job.hash[2] = 0x3e;
	job.hash[3] = 0xe4;
	strcpy(naming.folder, CUSTOM_EDITION_MAP_DIRECTORY);
	snprintf(naming.name, sizeof(naming.name), "%s_0e2b3ee4", name);
	snprintf(from, sizeof(from), "./%s_0e2b3ee4.map", name);
	snprintf(to, sizeof(to), "./%s.map", name);
	file_make(from);
	naming_finish(&naming, &job);
	renamed = access(to, F_OK) == 0;
	CHECK(renamed == (access(from, F_OK) != 0), "\"%s\" is there under both names, or neither", name);
	unlink(from);
	unlink(to);
	return renamed;
}

int main(int argc, char **argv)
{
	char const *case_name = argc > 1 ? argv[1] : "";
	int index;

	CASE("names")
	{
		for (index = 0; index < NUMBEROF(reserved_names); index++)
			CHECK(!map_share_name_receivable(reserved_names[index]), "\"%s\" was taken", reserved_names[index]);
		for (index = 0; index < NUMBEROF(own_names); index++)
		{
			CHECK(map_share_name_receivable(own_names[index]), "\"%s\" was refused", own_names[index]);
			CHECK(map_share_name_free(own_names[index]), "\"%s\" was taken for the game's", own_names[index]);
		}
		for (index = 0; index < NUMBEROF(stock_names); index++)
		{
			CHECK(map_share_name_receivable(stock_names[index]), "\"%s\" was refused", stock_names[index]);
			CHECK(!map_share_name_free(stock_names[index]), "\"%s\" was not taken for the game's", stock_names[index]);
		}
		return 0;
	}
	CASE("begin")
	{
		for (index = 0; index < NUMBEROF(reserved_names); index++)
		{
			CHECK(!begins(reserved_names[index], FLAG(_map_share_file_map)), "a download of \"%s\" began",
				reserved_names[index]);
		}
		for (index = 0; index < NUMBEROF(own_names); index++)
			CHECK(begins(own_names[index], FLAG(_map_share_file_map)), "\"%s\" was not asked for", own_names[index]);
		/* (the resource maps alone wanted, for a map there already) */
		CHECK(begins("hugeass", FLAG(_map_share_file_bitmaps)), "a map's resource maps were not asked for");
		return 0;
	}
	CASE("offered")
	{
		CHECK(begins("hugeass", FLAG(_map_share_file_map)) && !strcmp(offered_path(), "./hugeass.map"),
			"a map is put at %s", map_share_globals.download.files[0].final_path);
		file_make("./hugeass.map");
		CHECK(begins("hugeass", FLAG(_map_share_file_map)) && !strcmp(offered_path(), "./hugeass_0e2b3ee4.map"),
			"a second version is put at %s", map_share_globals.download.files[0].final_path);
		unlink("./hugeass.map");
		for (index = 0; index < NUMBEROF(stock_names); index++)
		{
			char expected[128];

			snprintf(expected, sizeof(expected), "./%s_0e2b3ee4.map", stock_names[index]);
			CHECK(begins(stock_names[index], FLAG(_map_share_file_map)) && !strcmp(offered_path(), expected),
				"a community map called \"%s\" is put at %s", stock_names[index],
				map_share_globals.download.files[0].final_path);
		}
		return 0;
	}
	/* a resource map's name taken by a file that is not one (the lookup passes it over, so it is asked for): the
	download goes on, the file left as it is until the resource map is there to take its place (map_share_restart.c) */
	CASE("offered-resource-map")
	{
		struct distributed_map_share_offer offer;
		struct distributed_map_share_offer_file file;

		memset(&offer, 0, sizeof(offer));
		memset(&file, 0, sizeof(file));
		CHECK(begins("hugeass", FLAG(_map_share_file_bitmaps)), "a map's resource maps were not asked for");
		strcpy(offer.level_name, map_share_globals.download.level_name);
		offer.result = _offer_ok;
		offer.file_count = 1;
		file.kind = _map_share_file_bitmaps;
		file.size = 1000;
		file_make("./bitmaps.map");
		download_offered(&offer, &file);
		CHECK(!fake_failed && map_share_globals.download.state == _download_transferring,
			"another file of its name kept a resource map from being downloaded");
		CHECK(!strcmp(map_share_globals.download.files[0].final_path, "./bitmaps.map") && !access("./bitmaps.map", F_OK),
			"the file was touched before the resource map was there");
		return 0;
	}
	/* the map asked for with a resource map, and only the resource map offered: refused, for the game could not be
	joined with what would come */
	CASE("offered-without-map")
	{
		struct distributed_map_share_offer offer;
		struct distributed_map_share_offer_file file;

		memset(&offer, 0, sizeof(offer));
		memset(&file, 0, sizeof(file));
		CHECK(begins("hugeass", (byte)(FLAG(_map_share_file_map) | FLAG(_map_share_file_bitmaps))),
			"a map and its resource map were not asked for");
		strcpy(offer.level_name, map_share_globals.download.level_name);
		offer.result = _offer_ok;
		offer.file_count = 1;
		file.kind = _map_share_file_bitmaps;
		file.size = 1000;
		download_offered(&offer, &file);
		free(map_share_globals.download.files[0].have);
		free(map_share_globals.download.files[0].asked);
		CHECK(fake_failed && map_share_globals.download.state == _download_failed,
			"an offer without the map asked for was taken");
		return 0;
	}
	CASE("named-back")
	{
		static char const *const kept[] = { "bitmaps", "Sounds", "loc", "bloodgulch", "A30", "bitmaps ", "loc." };

		CHECK(named_back("hugeass"), "a map was not given its name back");
		for (index = 0; index < NUMBEROF(kept); index++)
			CHECK(!named_back(kept[index]), "a map was given the name \"%s\"", kept[index]);
		return 0;
	}
	fprintf(stderr, "unknown case: %s\n", case_name);
	return 2;
}
