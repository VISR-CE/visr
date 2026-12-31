/* port: see saved_game_persist.h */
#include <stdlib.h>
#include "cseries.h"
#include "tag_files/files.h"
#include "saved_game_persist.h"
#include "math/real_math.h"
#include "main/main.h"
#include "cutscene/cinematics.h"
#include "game/game.h"
#include "game/players.h"
#include "interface/hud_messaging.h"
#include "interface/player_ui.h"
#include "interface/ui_widget.h"
#include "network_coop.h"
#include "halo_player_text.h"
#include "../src/input_replay.h"
#include "../src/port_config.h"
#include "../src/posix.h"

/* Every save file goes through here. The Apple builds have the host's writer (port/runtime/save_writer.c);
the desktop builds have no host, so there a checkpoint is not kept and a file is written whole through
posix_replace_file. Either way a file on the disk holds its old contents or all of the new ones. */
/* platform.h's */
void platform_translate_path(const char *xbox_path, char *host_path, unsigned long host_path_size);
enum { PERSIST_PATH_SIZE = 1024 };
#ifdef HALO_IOS
/* the host's (port/runtime/guest/runtime/guest_host.h) */
int host_save_checkpoint_store(const void *image, unsigned int size, const char *session_path, const char *target_path);
int host_save_checkpoint_load(void *image, unsigned int size);
int host_save_write_now(const char *session_path, const char *target_path, const void *image, unsigned int size);
int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size);
int host_save_copy_file(const char *session_path, const char *from_path, const char *to_path);
void host_save_file_pending(int change);
int host_save_writes_pending(void);
int host_save_checkpoint_failed(void);
#endif

/* a save of the player's failed (any thread), and the player knows (the game's thread) */
static volatile boolean save_failed;
static boolean save_failure_told;

boolean saved_game_run_is_the_players(
	void)
{
	/* a replay, a benchmark, a test, a runner or the map-picture tour loads levels and passes checkpoints too */
	return config_boolean("debug.scripted_run_saves") ||
		(!main_level_is_the_apps() && !input_replay_playing() && !config_scripted_run());
}

boolean saved_game_persist_allowed(
	void)
{
	return main_get_current_solo_level() != NONE &&
		player_spawn_count == 1 &&
		player_ui_get_active_player_profile_index(0) != NONE &&
		!network_coop_active() &&
		saved_game_run_is_the_players();
}

/* A path in the session folder (where the writer's temporary file goes; no file has this name on these builds)
   and the active profile's saved game's host path. A translation walks folders on the disk, and this runs on
   the game's thread at every checkpoint, so both are kept: the session's for the run, the saved game's until
   another profile's folder is asked for. */
static boolean persist_paths(
	char *session_path,
	char *target_path)
{
	static char kept_directory[256], kept_target[PERSIST_PATH_SIZE], kept_session[PERSIST_PATH_SIZE];
	char profile_directory[256];
	char xbox_path[256 + 16];

	if (!player_ui_get_path_to_local_player_profile_directory(0, profile_directory))
		return FALSE;
	if (strlen(profile_directory) + sizeof("savegame.bin") > sizeof(xbox_path))
		return FALSE;
	if (!kept_target[0] || strcmp(kept_directory, profile_directory))
	{
		strcpy(xbox_path, profile_directory);
		strcat(xbox_path, "savegame.bin");
		platform_translate_path(xbox_path, kept_target, PERSIST_PATH_SIZE);
		strcpy(kept_directory, profile_directory);
	}
	if (!kept_session[0])
		platform_translate_path("z:\\savegame.bin", kept_session, PERSIST_PATH_SIZE);
	strcpy(target_path, kept_target);
	strcpy(session_path, kept_session);
	return target_path[0] && session_path[0];
}

#ifndef HALO_IOS
static boolean persist_replace_host_file(
	const char *host_path,
	const void *data,
	long size)
{
	return host_path[0] && size >= 0 && posix_replace_file(host_path, data, (posix_ulong)size) == 0;
}
#endif

boolean saved_game_persist_checkpoint_store(
	const void *image,
	long size)
{
#ifdef HALO_IOS
	char session_path[PERSIST_PATH_SIZE] = "";
	char target_path[PERSIST_PATH_SIZE];
	boolean persist = config_boolean("saves.checkpoint_persist") &&
		saved_game_persist_allowed() &&
		persist_paths(session_path, target_path);

	return host_save_checkpoint_store(image, (unsigned int)size, session_path, persist ? target_path : NULL) != 0;
#else
	(void)image;
	(void)size;
	return FALSE;
#endif
}

boolean saved_game_persist_checkpoint_load(
	void *image,
	long size)
{
#ifdef HALO_IOS
	return host_save_checkpoint_load(image, (unsigned int)size) != 0;
#else
	(void)image;
	(void)size;
	return FALSE;
#endif
}

boolean saved_game_persist_write_now(
	const void *image,
	long size)
{
	char session_path[PERSIST_PATH_SIZE];
	char target_path[PERSIST_PATH_SIZE];

	boolean written;

#ifdef HALO_IOS
	written = persist_paths(session_path, target_path) &&
		host_save_write_now(session_path, target_path, image, (unsigned int)size) != 0;
#else
	written = persist_paths(session_path, target_path) &&
		persist_replace_host_file(target_path, image, size);
#endif
	/* (Save and Quit has its own dialog, pause_game_quit_to_main_menu) */
	if (!written)
		save_failure_told = TRUE;
	return written;
}

boolean saved_game_persist_replace_file(
	const char *path,
	const void *data,
	long size)
{
#ifdef HALO_IOS
	/* (translated at each write, which is rare and may be on any thread: nothing is kept between them) */
	char session_path[PERSIST_PATH_SIZE] = "";
	char target_path[PERSIST_PATH_SIZE] = "";
	boolean replaced;

	platform_translate_path("z:\\savegame.bin", session_path, PERSIST_PATH_SIZE);
	platform_translate_path(path, target_path, PERSIST_PATH_SIZE);
	replaced = session_path[0] && target_path[0] &&
		host_save_replace_file(session_path, target_path, data, (unsigned int)size) != 0;
#else
	char target_path[PERSIST_PATH_SIZE] = "";
	boolean replaced;

	platform_translate_path(path, target_path, PERSIST_PATH_SIZE);
	replaced = persist_replace_host_file(target_path, data, size);
#endif
	if (!replaced)
		save_failed = TRUE;
	return replaced;
}

boolean saved_game_persist_copy_file(
	const char *from_path,
	const char *to_path)
{
#ifdef HALO_IOS
	char session_path[PERSIST_PATH_SIZE] = "";
	char host_from_path[PERSIST_PATH_SIZE] = "";
	char host_to_path[PERSIST_PATH_SIZE] = "";
	boolean copied;

	platform_translate_path("z:\\savegame.bin", session_path, PERSIST_PATH_SIZE);
	platform_translate_path(from_path, host_from_path, PERSIST_PATH_SIZE);
	platform_translate_path(to_path, host_to_path, PERSIST_PATH_SIZE);
	copied = session_path[0] && host_from_path[0] && host_to_path[0] &&
		host_save_copy_file(session_path, host_from_path, host_to_path) != 0;
#else
	/* (saved games are a few megabytes at most: the copy is read whole, then written like any other file) */
	struct file_reference file;
	char host_to_path[PERSIST_PATH_SIZE] = "";
	void *data = NULL;
	unsigned long size = 0;
	boolean copied = FALSE;

	if (file_reference_create_from_path(&file, from_path, FALSE) &&
		file_open(&file, FLAG(_permission_read_bit)))
	{
		size = file_get_eof(&file);
		data = malloc(size ? size : 1);
		copied = data && file_read(&file, size, data);
		file_close(&file);
	}
	platform_translate_path(to_path, host_to_path, PERSIST_PATH_SIZE);
	copied = copied && persist_replace_host_file(host_to_path, data, (long)size);
	free(data);
#endif
	if (!copied)
		save_failed = TRUE;
	return copied;
}

void saved_game_persist_write_pending(
	boolean pending)
{
#ifdef HALO_IOS
	host_save_file_pending(pending ? 1 : -1);
#else
	(void)pending;
#endif
}

boolean saved_game_persist_writes_pending(
	void)
{
#ifdef HALO_IOS
	return host_save_writes_pending() != 0;
#else
	return FALSE;
#endif
}

void saved_game_persist_note_failure(
	void)
{
	save_failed = TRUE;
}

void saved_game_persist_update(
	boolean main_menu_loaded)
{
	short local_index;

	if (save_failure_told)
		return;
#ifdef HALO_IOS
	if (!save_failed && !host_save_checkpoint_failed())
		return;
#else
	if (!save_failed)
		return;
#endif
	/* (the main menu is a game in progress too, with a player and no HUD) */
	if (main_menu_loaded)
	{
		display_error_text_deferred((wchar_t const *)player_text_wide(_text_saves_failed_menu), NONE);
		save_failure_told = TRUE;
	}
	else if (game_in_progress())
	{
		/* (a cutscene has no HUD, and a paused game's is behind the menu) */
		if (cinematic_in_progress() || game_time_get_paused())
			return;
		for (local_index = 0; local_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_index++)
		{
			if (local_player_get_player_index(local_index) != NONE)
			{
				hud_print_message(local_index, (wchar_t const *)player_text_wide(_text_saves_failed_play));
				save_failure_told = TRUE;
			}
		}
	}
}
