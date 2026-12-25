/*
FAILED_CHECK.C

The journal of failed checks. A failed assertion or halt ends the game, and until now left one line in debug.txt
and a crash report whose reason is that line. This writes a record of it (failed_check_journal.h) to
failed_checks.jsonl in the data folder first: the place, the check, how often it has failed in this run, the map,
the kind of game and this machine's part in it, the tick, and the addresses of the calling frames, which
llvm-symbolizer turns into functions with the build's guest image.

The record stays on the device: nothing reads the file but a person looking in the data folder. It also names the
check's kind (failed_check_policy.h), which changes nothing yet.
*/

/* ---------- headers */

#include "cseries.h"
#include "cseries_windows.h"
#include "errors.h"
#include "game/game.h"
#include "game/game_engine.h"
#include "failed_check.h"
#include "failed_check_journal.h"
#include "failed_check_policy.h"

#include <stdio.h>
#include <string.h>
#include <time.h>

/* ---------- constants */

/* in the data folder, which is d:\ to the game's file calls (port/linux/include/stdio.h): a path that names the folder
itself would have it put before it once more, and lead nowhere */
#define FAILED_CHECK_FILE_NAME "failed_checks.jsonl"
#define FAILED_CHECK_PATH "d:\\" FAILED_CHECK_FILE_NAME
#define FAILED_CHECK_OLD_PATH "d:\\failed_checks.old.jsonl"

/* ---------- prototypes */

#ifdef HALO_IOS
void host_sdl_app_version(char *buffer, unsigned int size);
void host_sdl_app_build(char *buffer, unsigned int size);
#endif

/* ---------- globals */

static struct failed_check_journal failed_check_journal;
static volatile long failed_check_busy;

/* ---------- private code */

static void failed_check_build(char *build, unsigned int size)
{
	build[0] = 0;
#ifdef HALO_IOS
	{
		char version[40] = "", number[40] = "";

		host_sdl_app_version(version, sizeof(version));
		host_sdl_app_build(number, sizeof(number));
		version[sizeof(version) - 1] = 0;
		number[sizeof(number) - 1] = 0;
		snprintf(build, size, "%s (%s)", version, number);
	}
#else
	(void)size;
#endif
}

static char const *failed_check_role(void)
{
	switch (game_connection())
	{
	case _game_connection_local: return "local";
	case _game_connection_network_client: return "client";
	case _game_connection_network_server: return "host";
	case _game_connection_film_playback: return "film";
	default: return "";
	}
}

/* append a record's line to the journal file, setting the file aside as the one older copy when it has grown too
large; the file is closed again before this returns, so the line is with the system when the process ends */
static boolean failed_check_write(char const *text, int length)
{
	boolean written = FALSE;
	FILE *file;

	file = fopen(FAILED_CHECK_PATH, "ab");
	if (file && !fseek(file, 0, SEEK_END) && ftell(file) > FAILED_CHECK_MAXIMUM_FILE_BYTES)
	{
		fclose(file);
		remove(FAILED_CHECK_OLD_PATH);
		rename(FAILED_CHECK_PATH, FAILED_CHECK_OLD_PATH);
		file = fopen(FAILED_CHECK_PATH, "ab");
	}

	if (file)
	{
		written = fwrite(text, 1, (size_t)length, file) == (size_t)length;
		written = !fflush(file) && written;
		written = !fclose(file) && written;
	}

	return written;
}

/* ---------- public code */

boolean failed_check(
	char const *file,
	long line,
	char const *expression,
	char const *check)
{
	static char text[FAILED_CHECK_RECORD_SIZE];
	static char build[96];
	short kind;
	boolean stops;

	if (!file)
	{
		file = "";
	}

	kind = failed_check_kind(file, line, expression);
	stops = failed_check_stops(kind) != 0;

	/* one record at a time; a check that fails while one is written (in what this calls, or on another thread) goes
	without, and stops as it would have */
	if (!__sync_lock_test_and_set(&failed_check_busy, 1))
	{
		struct failed_check_record record;
		int wanted;

		memset(&record, 0, sizeof(record));
		record.time = (long long)time(NULL);
		record.count = failed_check_note(&failed_check_journal, file, line, record.time, stops, &wanted);
		if (wanted)
		{
			failed_check_build(build, sizeof(build));
			record.build = build;
			record.file = file;
			record.line = line;
			record.expression = expression ? expression : "";
			record.check = check ? check : "";
			record.shape = failed_check_shape_name(failed_check_shape(expression));
			record.kind = failed_check_kind_name(kind);
			record.stopped = stops;
			record.map = game_loaded_map_name();
			record.game = !record.map[0] ? "none" : game_engine_running() ? "multiplayer" : "campaign";
			record.role = failed_check_role();
			record.tick = game_time_initialized() ? game_time_get() : NONE;
			record.call_count = stack_walk_addresses(record.calls, NUMBEROF(record.calls), 0);

			if (failed_check_write(text, failed_check_record_format(text, sizeof(text), &record)))
			{
				error(_error_silent, "failed check %s,#%d noted in %s (%s, failure %lu of this run)", file, line,
					FAILED_CHECK_FILE_NAME, record.kind, record.count);
			}
			else
			{
				error(_error_silent, "failed check %s,#%d could not be noted in %s", file, line,
					FAILED_CHECK_FILE_NAME);
			}
		}

		__sync_lock_release(&failed_check_busy);
	}

	return stops;
}
