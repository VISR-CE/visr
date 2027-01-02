/*
PLAYER_PROFILE.C

symbols in this file:
001B07E0 0060:
	_player_profiles_dispose (0000)
001B0840 0020:
	_player_profiles_enumerate_available_to_local_player_index (0000)
001B0860 0030:
	_player_profile_delete (0000)
001B0890 0130:
	_player_profile_get_from_path (0000)
001B09C0 0010:
	_player_profile_number_of_available_primary_colors (0000)
001B09D0 0090:
	_player_profile_get_rgb_color (0000)
001B0A60 0310:
	_player_profile_get_highest_completed_solo_level (0000)
001B0D70 0010:
	_player_profile_get_enclosing_directory_path (0000)
001B0D80 00b0:
	_build_default_profile (0000)
001B0E30 0280:
	_player_profile_read (0000)
001B10B0 0160:
	_player_profile_write_thread_proc (0000)
001B1210 01d0:
	_player_profile_new (0000)
001B13E0 0060:
	_player_profile_get (0000)
001B1440 0050:
	_player_profile_get_argb_color (0000)
001B1490 0020:
	_player_profile_get_random_good_color (0000)
001B14B0 0020:
	_player_profile_get_random_color (0000)
001B14D0 0120:
	_player_profile_create_default_profiles_on_disk (0000)
001B15F0 00a0:
	_player_profile_write (0000)
001B1690 0020:
	_player_profiles_initialize (0000)
001B16B0 0040:
	_player_profile_save (0000)
001B16F0 00c0:
	_player_profile_save_last_level_played (0000)
001B17B0 00e0:
	_player_profile_save_level_completed (0000)
002A8430 003c:
	??_C@_0DM@NLGMBPHE@waiting?5for?5asynchronous?5player?5@ (0000)
002A846C 0037:
	??_C@_0DH@HAKHJMPK@player_profile_delete?$CI?$CJ?5failed?5?$CI@ (0000)
002A84A4 0023:
	??_C@_0CD@MKCOKJEP@failed?5to?5open?5player?5profile?5fi@ (0000)
002A84C8 001e:
	??_C@_0BO@NCKKNDPE@failed?5to?5read?5player?5profile?$AA@ (0000)
002A84E8 0027:
	??_C@_0CH@JNHLCLHF@checksum?5failed?5on?5player?5profil@ (0000)
002A8510 0015:
	??_C@_0BF@CBGBCFBJ@full_path?5?$CG?$CG?5profile?$AA@ (0000)
002A8528 002c:
	??_C@_0CM@FCBBDNNL@c?3?2halo?2SOURCE?2saved?5games?2playe@ (0000)
002A8554 001f:
	??_C@_0BP@MEGJCLGO@profile?5?$CG?$CG?5level?5?$CG?$CG?5difficulty?$AA@ (0000)
002A8574 0030:
	??_C@_0DA@HDHACNBF@unknown?5default?5profile?5configur@ (0000)
002A85A4 003e:
	??_C@_0DO@LAANFIGE@?$CIprofile?5?$CB?$DN?5NULL?$CJ?5?$CG?$CG?5?$CIi?$DO?$DN0?$CJ?5?$CG?$CG?5?$CI@ (0000)
002A85E8 0050:
	??_C@_0FA@LJKGPDPC@failed?5to?5get?5saved?5game?5files?5m@ (0000)
002A8638 0028:
	??_C@_0CI@FKNBKFEC@failed?5to?5read?5player?5profile?5fr@ (0000)
002A8660 004e:
	??_C@_0EO@GPPPPIDI@checksum?5failed?5on?5player?5profil@ (0000)
002A86B0 0038:
	??_C@_0DI@OJDDKHHL@waiting?5for?5asynchronous?5player?5@ (0000)
002A86E8 0019:
	??_C@_0BJ@PCHLPGBN@end?5player?5profile?5write?$AA@ (0000)
002A8704 002e:
	??_C@_0CO@BDMJPAMG@metadata?5name?5may?5not?5match?5game@ (0000)
002A8734 0027:
	??_C@_0CH@JHKEOGPG@failed?5to?5write?5player?5profile?5t@ (0000)
002A875C 001b:
	??_C@_0BL@IELAHCC@begin?5player?5profile?5write?$AA@ (0000)
002A8778 002c:
	??_C@_0CM@MOJFCEID@failed?5to?5open?5newly?5created?5pla@ (0000)
002A87A4 0032:
	??_C@_0DC@FAJPEHGL@failed?5to?5initialize?5newly?5creat@ (0000)
002A87D8 003e:
	??_C@_0DO@JBICLLBJ@?$CD?$CD?$CD?5DEBUG?5unlocking?5all?5solo?5lev@ (0000)
002A8818 0041:
	??_C@_0EB@MNDMAHGB@failed?5to?5create?1update?5default?5@ (0000)
002A885C 0031:
	??_C@_0DB@HMAPCDAL@failed?5to?5close?5default?5player?5p@ (0000)
002A8890 0032:
	??_C@_0DC@MFJJMMHK@z?3?2saved?2player_profiles?2default@ (0000)
002A88C4 0035:
	??_C@_0DF@LHIOELOG@?$CIlevel?$DO?$DN0?$CJ?5?$CG?$CG?5?$CIlevel?$DMNUMBER_OF_S@ (0000)
002A8900 0062:
	??_C@_0GC@HGEBHOGG@failed?5to?5save?5player?8s?5current?5@ (0000)
002A8968 007d:
	??_C@_0HN@FLNBFKEC@?$CIlevel?$DO?$DN0?$CJ?5?$CG?$CG?5?$CIlevel?$DMNUMBER_OF_S@ (0000)
00316880 0048:
	_profile_color_table (0000)
004D27E8 006c:
	_player_profile_globals (0000)
*/

/* ---------- headers */

#include "cseries/cseries.h"
#include "bungie_net/common/thread.h"
#include "cseries/errors.h"
#include "math/real_math.h"
#include "tag_files/files.h"
#include "text/unicode.h"
#include "game/game.h"
#include "main/main.h"
#include "networking/network_connection.h"
#include "interface/player_ui.h"
#include "saved games/saved_game_files.h"
#include "saved games/player_profile.h"
#include "player_input_profile.h"
#include "saved_game_persist.h" /* port: the one writer of a profile's file */

#include <xtl.h>

/* ---------- constants */

enum
{
	NUMBER_OF_AVAILABLE_PRIMARY_COLORS = 18,
	NUMBER_OF_GOOD_RANDOM_COLORS = 3,
	NUMBER_OF_RANDOM_COLORS = 17,
	DEFAULT_LOOK_SENSITIVITY = 3
};

enum
{
	_default_player_profile_standard = 0,
	_default_player_profile_inverted
};

/* ---------- macros */

/* ---------- structures */

typedef char verify_player_profile_size[
	sizeof(struct player_profile) == 0x30 ? 1 : -1];

struct player_profile_file_block
{
	struct player_profile profile;
	XCALCSIG_SIGNATURE checksum;
	byte padding[SAVED_GAME_FILE_BLOCK_SIZE -
		sizeof(struct player_profile) - sizeof(XCALCSIG_SIGNATURE)];
};

typedef char verify_player_profile_file_block_size[
	sizeof(struct player_profile_file_block) == SAVED_GAME_FILE_BLOCK_SIZE ? 1 : -1];

struct player_profile_write_request
{
	long player_profile_index;
	struct player_profile profile;
};

struct player_profile_runtime_globals
{
	struct player_profile default_profile;
	struct player_profile_write_request write_request;
	struct thread_reference *thread;
	boolean initialized;
};

typedef char verify_player_profile_thread_offset[
	offsetof(struct player_profile_runtime_globals, thread) == 0x64 ? 1 : -1];
typedef char verify_player_profile_initialized_offset[
	offsetof(struct player_profile_runtime_globals, initialized) == 0x68 ? 1 : -1];
typedef char verify_player_profile_globals_size[
	sizeof(struct player_profile_runtime_globals) == 0x6C ? 1 : -1];

/* port: what the next write thread also does about the input extension (player_input_profile.h). Kept apart
from player_profile_runtime_globals, whose layout is size-asserted */
static struct
{
	boolean write_base;
	boolean write_input;
	struct player_input_profile input;
} player_profile_input_request;

typedef char verify_input_region_fits_padding[
	PLAYER_INPUT_REGION_OFFSET == sizeof(struct player_profile) + sizeof(XCALCSIG_SIGNATURE) &&
	offsetof(struct player_profile_file_block, checksum) == sizeof(struct player_profile) &&
	PLAYER_INPUT_REGION_SIZE <= sizeof(((struct player_profile_file_block *)0)->padding) ? 1 : -1];

/* ---------- prototypes */

static void build_default_profile(
	struct player_profile *profile,
	long i);
static boolean player_profile_read(
	long player_profile_index,
	struct player_profile *profile);
static unsigned long __stdcall player_profile_write_thread_proc(
	void *input);
static void player_profile_create_default_profiles_on_disk(
	void);
static void player_profile_write(
	long player_profile_index,
	struct player_profile *profile,
	struct player_input_profile *input);

/* ---------- globals */

static long profile_color_table[NUMBER_OF_AVAILABLE_PRIMARY_COLORS] =
{
	0x00FFFFFF,
	0x00000000,
	0x00FE0000,
	0x000201E3,
	0x00707E71,
	0x00FFFF01,
	0x0000FF01,
	0x00FF56B9,
	0x00AB10F4,
	0x0001FFFF,
	0x006493ED,
	0x00FF7F00,
	0x001ECC91,
	0x00006401,
	0x00603814,
	0x00C69C6C,
	0x009D0B0E,
	0x00F5999E,
};

struct player_profile_runtime_globals player_profile_globals = { 0 };

/* ---------- public code */

void player_profiles_dispose(
	void)
{
	if (player_profile_globals.thread)
	{
		error(
			_error_silent,
			"waiting for asynchronous player profile writes to finish...");
		while (!thread_has_exited(player_profile_globals.thread))
		{
		}
		dispose_thread(player_profile_globals.thread);
		player_profile_globals.thread = NULL;
	}

	csmemset(
		&player_profile_globals,
		0,
		sizeof(player_profile_globals));

	return;
}

void player_profiles_enumerate_available_to_local_player_index(
	short local_player_index,
	word *number_of_profiles,
	long *player_profile_indices,
	boolean include_default_profiles)
{
	saved_game_files_enumerate_available_to_local_player_index(
		local_player_index,
		_saved_game_file_type_player_profile,
		number_of_profiles,
		player_profile_indices,
		include_default_profiles);

	return;
}

void player_profile_delete(
	long player_profile_index)
{
	if (player_profile_index != NONE &&
		!delete_enumerated_saved_game_file(player_profile_index))
	{
		error(
			_error_silent,
			"player_profile_delete() failed (profile index= #0x%lX)",
			player_profile_index);
	}

	return;
}

boolean player_profile_get_from_path(
	char *full_path,
	struct player_profile *profile)
{
	boolean succeeded = FALSE;
	byte block[SAVED_GAME_FILE_BLOCK_SIZE];
	struct file_reference file;
	XCALCSIG_SIGNATURE checksum;

	match_assert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0xD8, full_path && profile);

	if (file_reference_create_from_path(&file, full_path, FALSE) &&
		file_open(&file, FLAG(_permission_read_bit)))
	{
		if (file_read(&file, SAVED_GAME_FILE_BLOCK_SIZE, block))
		{
			saved_game_file_generate_checksum(block, sizeof(struct player_profile), &checksum);

			if (!csmemcmp(&checksum, block+sizeof(struct player_profile), sizeof(checksum)))
			{
				csmemcpy(profile, block, sizeof(struct player_profile));
				succeeded = TRUE;
			}
			else
			{
				error(_error_silent, "checksum failed on player profile file");
			}
		}
		else
		{
			error(_error_silent, "failed to read player profile");
		}

		file_close(&file);
	}
	else
	{
		error(_error_silent, "failed to open player profile file");
	}

	return succeeded;
}

word player_profile_number_of_available_primary_colors(
	void)
{
	return NUMBER_OF_AVAILABLE_PRIMARY_COLORS;
}

real_rgb_color player_profile_get_rgb_color(
	long color_index)
{
	long color;
	real_rgb_color rgb_color;

	color_index = color_index < NUMBER_OF_AVAILABLE_PRIMARY_COLORS - 1 ?
		color_index : NUMBER_OF_AVAILABLE_PRIMARY_COLORS - 1;
	color_index = color_index < 0 ? 0 : color_index;
	color = profile_color_table[color_index];

	rgb_color.red = ((color >> 16) & 0xFF) / 255.f;
	rgb_color.green = ((color >> 8) & 0xFF) / 255.f;
	rgb_color.blue = (color & 0xFF) / 255.f;
	return rgb_color;
}

void player_profile_get_highest_completed_solo_level(
	struct player_profile *profile,
	short *level,
	short *difficulty)
{
	long i;

	match_assert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x1B8, profile && level && difficulty);

	*level = NONE;
	*difficulty = _game_difficulty_level_normal;

	for (i = 0; i < NUMBER_OF_SINGLE_PLAYER_LEVELS; i++)
	{
		if (profile->single_player_map_flags[i])
		{
			if (TEST_FLAG(profile->single_player_map_flags[i], _game_difficulty_level_impossible))
			{
				*level = (short)i;
				*difficulty = _game_difficulty_level_impossible;
			}
			else if (TEST_FLAG(profile->single_player_map_flags[i], _game_difficulty_level_hard))
			{
				*level = (short)i;
				*difficulty = _game_difficulty_level_hard;
			}
			else if (TEST_FLAG(profile->single_player_map_flags[i], _game_difficulty_level_normal))
			{
				*level = (short)i;
				*difficulty = _game_difficulty_level_normal;
			}
			else if (TEST_FLAG(profile->single_player_map_flags[i], _game_difficulty_level_easy))
			{
				*level = (short)i;
				*difficulty = _game_difficulty_level_easy;
			}
		}
	}

	return;
}

boolean player_profile_get_enclosing_directory_path(
	long profile,
	char *full_path)
{
	return saved_game_file_get_path_to_enclosing_directory(profile, full_path);
}

long player_profile_new(
	short local_player_index,
	wchar_t *name)
{
	/* port: the record is built first and the file is made with it, in one replacement
	(create_enumerated_saved_game_file_with_block). The game made a blank file, opened it and wrote the record
	into it. */
	struct player_profile_file_block block = {0};
	struct player_profile *profile = &block.profile;
	long player_profile_index;
	long level;

	csmemset(profile, 0, sizeof(struct player_profile));
	profile->primary_color_index = NONE;
	profile->controller_settings.look_sensitivity = DEFAULT_LOOK_SENSITIVITY;
	profile->controller_settings.invert_look = FALSE;
	profile->controller_settings.flight_stick_aircraft_controls = FALSE;
	profile->controller_settings.ingame_help_disabled = FALSE;
	profile->controller_settings.vibration_disabled = FALSE;
	profile->last_single_player_map_played = 0;
	profile->controller_settings.button_preset = _button_preset_standard;
	profile->controller_settings.joystick_preset = _joystick_preset_standard;
	profile->flags = 0;
	ustrncpy(profile->player_name, name, MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1);
	profile->player_name[MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1] = 0;

	error(_error_silent, "### DEBUG unlocking all solo levels for newly created profile");

	for (level = 0; level < NUMBER_OF_SINGLE_PLAYER_LEVELS; level++)
	{
		long difficulty = 0;

		do
		{
			profile->single_player_map_flags[level] |= FLAG(difficulty);
			difficulty++;
		}
		while (difficulty < NUMBER_OF_GAME_DIFFICULTY_LEVELS);
	}

	saved_game_file_generate_checksum(&block.profile, sizeof(block.profile),
		&block.checksum);

	player_profile_index = create_enumerated_saved_game_file_with_block(
		_saved_game_file_type_player_profile,
		local_player_index,
		name,
		&block);

	if (player_profile_index == NONE)
	{
		error(_error_silent, "failed to create new player profile");
	}

	return player_profile_index;
}

boolean player_profile_get(
	long player_profile_index,
	struct player_profile *profile)
{
	boolean succeeded = FALSE;

	match_vassert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0xC2, profile, "profile");

	if (player_profile_index == NONE)
	{
		csmemcpy(
			profile,
			&player_profile_globals.default_profile,
			sizeof(struct player_profile));
	}
	else
	{
		succeeded = player_profile_read(player_profile_index, profile);
	}

	return succeeded;
}

real_argb_color player_profile_get_argb_color(
	long color_index)
{
	real_argb_color argb_color;
	real_rgb_color rgb_color;

	rgb_color = player_profile_get_rgb_color(color_index);
	argb_color.alpha = 1.f;
	argb_color.rgb = rgb_color;

	return argb_color;
}

long player_profile_get_random_good_color(
	void)
{
	return seed_random_range(
		get_global_local_random_seed_address(),
		0,
		NUMBER_OF_GOOD_RANDOM_COLORS);
}

long player_profile_get_random_color(
	void)
{
	return seed_random_range(
		get_global_local_random_seed_address(),
		0,
		NUMBER_OF_RANDOM_COLORS);
}

void player_profiles_initialize(
	void)
{
	csmemset(
		&player_profile_globals,
		0,
		sizeof(player_profile_globals));
	player_profile_globals.initialized = TRUE;
	player_profile_create_default_profiles_on_disk();

	return;
}

void player_profile_save(
	long player_profile_index,
	struct player_profile *profile)
{
	match_vassert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x100, profile, "profile");

	if (player_profile_index != NONE)
	{
		player_profile_write(player_profile_index, profile, NULL);
	}

	return;
}

/* port: the profile and its input settings, in one write */
void player_profile_save_with_input(
	long player_profile_index,
	struct player_profile *profile,
	struct player_input_profile *input)
{
	if (player_profile_index != NONE)
	{
		player_profile_write(player_profile_index, profile, input);
	}

	return;
}

/* port: only the input settings; the record and its checksum stay as the file has them */
void player_profile_save_input(
	long player_profile_index,
	struct player_input_profile *input)
{
	if (player_profile_index != NONE)
	{
		player_profile_write(player_profile_index, NULL, input);
	}

	return;
}

/* port: the input settings of a profile: its file's extension, the defaults for an older profile, a default
profile or a damaged or newer record. TRUE when the file was read */
boolean player_profile_get_input(
	long player_profile_index,
	struct player_input_profile *input)
{
	boolean succeeded = FALSE;
	byte block[SAVED_GAME_FILE_BLOCK_SIZE];
	struct file_reference file;
	struct player_input_extension extension;

	player_input_extension_defaults(&extension);
	if (player_profile_index != NONE && TEST_FLAG(player_profile_index, _saved_game_file_index_valid_bit))
	{
		if (player_profile_globals.thread)
		{
			while (!thread_has_exited(player_profile_globals.thread))
			{
			}
			dispose_thread(player_profile_globals.thread);
			player_profile_globals.thread = NULL;
		}

		if (saved_game_files_take_mutex())
		{
			if (saved_game_file_open(&file, player_profile_index))
			{
				if (file_read(&file, SAVED_GAME_FILE_BLOCK_SIZE, block))
				{
					/* (the extension is its own checksummed record: a sanitized base does not discard it) */
					player_input_extension_decode(block + PLAYER_INPUT_REGION_OFFSET, &extension);
					succeeded = TRUE;
				}
				saved_game_file_close(&file, player_profile_index);
			}
			saved_game_files_release_mutex();
		}
	}
	*input = extension.values;
	return succeeded;
}

void player_profile_save_last_level_played(
	short local_player_index)
{
	struct player_profile profile;
	short level = main_get_current_solo_level();
	long player_profile_index;

	match_assert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x17A, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	/* port: a level the player did not start is not the profile's to record */
	if (level != NONE && saved_game_run_is_the_players())
	{
		match_assert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x17D, (level>=0) && (level<NUMBER_OF_SINGLE_PLAYER_LEVELS));

		player_profile_index = player_ui_get_active_player_profile_index(local_player_index);

		if (player_profile_index != NONE)
		{
			player_ui_get_active_player_profile(local_player_index, &profile);

			if (profile.last_single_player_map_played != level)
			{
				profile.last_single_player_map_played = level;
				player_profile_save(player_profile_index, &profile);
			}

			player_ui_update_active_player_profile_record(
				local_player_index,
				player_profile_index,
				&profile);
		}
	}

	return;
}

void player_profile_save_level_completed(
	short local_player_index)
{
	struct player_profile profile;
	short level;
	short difficulty;
	long player_profile_index;

	match_assert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x197, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	level = main_get_current_solo_level();
	difficulty = game_difficulty_level_get();
	/* port: a level not in the campaign (a Custom Edition map's, played
	alone or as network co-op) or one the player did not start is not the
	profile's to record */
	if (level == NONE || !saved_game_run_is_the_players())
		return;

	match_assert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x19D, (level>=0) && (level<NUMBER_OF_SINGLE_PLAYER_LEVELS) && (difficulty >= 0) && (difficulty < NUMBER_OF_GAME_DIFFICULTY_LEVELS));

	player_profile_index = player_ui_get_active_player_profile_index(local_player_index);

	if (player_profile_index != NONE)
	{
		player_ui_get_active_player_profile(local_player_index, &profile);

		profile.single_player_map_flags[level] |= FLAG(difficulty);

		player_profile_write(player_profile_index, &profile, NULL);

		player_ui_update_active_player_profile_record(
			local_player_index,
			player_profile_index,
			&profile);
	}
	else
	{
		error(
			_error_silent,
			"failed to save player's current level as being completed because the player profile was not found");
	}

	return;
}

/* ---------- private code */

static void build_default_profile(
	struct player_profile *profile,
	long i)
{
	match_assert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x237, (profile != NULL) && (i>=0) && (i<NUMBER_OF_DEFAULT_PROFILES));

	csmemset(profile, 0, sizeof(struct player_profile));

	profile->primary_color_index = NONE;
	profile->controller_settings.look_sensitivity = DEFAULT_LOOK_SENSITIVITY;
	profile->controller_settings.invert_look = FALSE;
	profile->controller_settings.flight_stick_aircraft_controls = FALSE;
	profile->controller_settings.ingame_help_disabled = FALSE;
	profile->flags |= (word)(FLAG(_player_profile_default_profile_bit) | (i<<8));
	profile->controller_settings.vibration_disabled = FALSE;
	profile->last_single_player_map_played = 0;

	switch (i)
	{
		case _default_player_profile_standard:
			profile->controller_settings.button_preset = _button_preset_standard;
			profile->controller_settings.joystick_preset = _joystick_preset_standard;
			break;

		case _default_player_profile_inverted:
			profile->controller_settings.invert_look = TRUE;
			profile->controller_settings.button_preset = _button_preset_standard;
			profile->controller_settings.joystick_preset = _joystick_preset_standard;
			break;

		default:
			match_vassert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x252, FALSE, "unknown default profile configuration requested");
			break;
	}

	return;
}

static boolean player_profile_read(
	long player_profile_index,
	struct player_profile *profile)
{
	boolean succeeded = FALSE;
	byte block[SAVED_GAME_FILE_BLOCK_SIZE];
	struct file_reference file;
	XCALCSIG_SIGNATURE checksum;
	struct player_profile sanitized_profile;

	match_vassert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x261, profile, "profile");

	if (player_profile_globals.thread)
	{
		error(
			_error_silent,
			"waiting for asynchronous player profile io to finish...");
		while (!thread_has_exited(player_profile_globals.thread))
		{
		}
		dispose_thread(player_profile_globals.thread);
		player_profile_globals.thread = NULL;
	}

	if (TEST_FLAG(player_profile_index, _saved_game_file_index_valid_bit))
	{
		if (saved_game_files_take_mutex())
		{
			if (saved_game_file_open(&file, player_profile_index))
			{
				if (file_read(&file, SAVED_GAME_FILE_BLOCK_SIZE, block))
				{
					saved_game_file_generate_checksum(block, sizeof(struct player_profile), &checksum);

					if (!csmemcmp(&checksum, block+sizeof(struct player_profile), sizeof(checksum)))
					{
						csmemcpy(profile, block, sizeof(struct player_profile));
					}
					else
					{
						error(
							_error_silent,
							"checksum failed on player profile file, sanitizing memory resident version...");

						csmemset(&sanitized_profile, 0, sizeof(sanitized_profile));
						sanitized_profile.primary_color_index = NONE;
						sanitized_profile.controller_settings.look_sensitivity = DEFAULT_LOOK_SENSITIVITY;
						sanitized_profile.controller_settings.invert_look = FALSE;
						sanitized_profile.controller_settings.flight_stick_aircraft_controls = FALSE;
						sanitized_profile.controller_settings.ingame_help_disabled = FALSE;
						sanitized_profile.controller_settings.vibration_disabled = FALSE;
						sanitized_profile.last_single_player_map_played = 0;
						sanitized_profile.controller_settings.button_preset = _button_preset_standard;
						sanitized_profile.controller_settings.joystick_preset = _joystick_preset_standard;
						sanitized_profile.flags = 0;
						ustrncpy(
							sanitized_profile.player_name,
							saved_game_file_get_display_name(player_profile_index),
							MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1);
						sanitized_profile.player_name[MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1] = 0;
						csmemcpy(profile, &sanitized_profile, sizeof(struct player_profile));
					}

					/* a sanitized profile still counts as a successful get */
					succeeded = TRUE;
				}
				else
				{
					error(_error_silent, "failed to read player profile from file");
				}

				saved_game_file_close(&file, player_profile_index);
			}
			else
			{
				error(_error_silent, "failed to open player profile file");
			}

			saved_game_files_release_mutex();
		}
		else
		{
			error(
				_error_silent,
				"failed to get saved game files mutex; perhaps another operation is in progress?");
		}
	}
	else
	{
		error(
			_error_silent,
			"checksum failed on player profile file, sanitizing memory resident version...");

		csmemset(&sanitized_profile, 0, sizeof(sanitized_profile));
		sanitized_profile.primary_color_index = NONE;
		sanitized_profile.controller_settings.look_sensitivity = DEFAULT_LOOK_SENSITIVITY;
		sanitized_profile.controller_settings.invert_look = FALSE;
		sanitized_profile.controller_settings.flight_stick_aircraft_controls = FALSE;
		sanitized_profile.controller_settings.ingame_help_disabled = FALSE;
		sanitized_profile.controller_settings.vibration_disabled = FALSE;
		sanitized_profile.last_single_player_map_played = 0;
		sanitized_profile.controller_settings.button_preset = _button_preset_standard;
		sanitized_profile.controller_settings.joystick_preset = _joystick_preset_standard;
		sanitized_profile.flags = 0;
		ustrncpy(
			sanitized_profile.player_name,
			saved_game_file_get_display_name(player_profile_index),
			MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1);
		sanitized_profile.player_name[MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1] = 0;
		csmemcpy(profile, &sanitized_profile, sizeof(struct player_profile));

		succeeded = TRUE;
	}

	return succeeded;
}

static unsigned long __stdcall player_profile_write_thread_proc(
	void *input)
{
	struct player_profile_write_request *request = input;
	struct player_profile_file_block block = {0};
	byte old_block[SAVED_GAME_FILE_BLOCK_SIZE], new_block[SAVED_GAME_FILE_BLOCK_SIZE];
	struct file_reference file;
	boolean saved = FALSE; /* port */

	match_vassert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x2D7, input, "input");

	error(_error_silent, "begin player profile write");

	if (saved_game_files_take_mutex())
	{
		long player_profile_index = request->player_profile_index;
		struct player_profile *profile = &request->profile;

		if (saved_game_file_open(&file, player_profile_index))
		{
			/* port: what the file holds now, so that a write of the record alone keeps the input extension and a
			write of the extension alone keeps the record and its checksum byte for byte */
			boolean have_old = file_set_position(&file, 0) &&
				file_read(&file, SAVED_GAME_FILE_BLOCK_SIZE, old_block);
			boolean write;
			boolean closed;

			if (player_profile_input_request.write_base)
			{
				csmemcpy(&block.profile, profile, sizeof(struct player_profile));
				saved_game_file_generate_checksum(&block.profile, sizeof(block.profile),
					&block.checksum);
			}
			/* port: the new block is the old one with the record and/or the input extension replaced */
			write = player_input_block_merge(have_old ? old_block : NULL,
				player_profile_input_request.write_base ? (byte *)&block : NULL,
				player_profile_input_request.write_input ? &player_profile_input_request.input : NULL,
				new_block);

			/* port: the handle was for the read alone. The new block replaces the file whole
			(saved_game_file_write_block); a write that fails leaves the profile as it was, where the game
			deleted it. */
			closed = saved_game_file_close(&file, player_profile_index);

			saved = write && saved_game_file_write_block(player_profile_index, new_block);
			if (!saved)
			{
				error(_error_silent, "failed to write player profile to file");
			}

			if (closed && saved &&
				player_profile_input_request.write_base &&
				!synchronize_metadata_display_name_with_profile_name(player_profile_index, profile->player_name))
			{
				error(_error_silent, "metadata name may not match game display name");
			}
		}
		else
		{
			error(_error_silent, "failed to open player profile file");
		}

		saved_game_files_release_mutex();
	}
	else
	{
		error(
			_error_silent,
			"failed to get saved game files mutex; perhaps another operation is in progress?");
	}

	error(_error_silent, "end player profile write");
	/* port: the menu shows the new value already, so whatever stopped the write is told to the player */
	if (!saved)
		saved_game_persist_note_failure();
	saved_game_persist_write_pending(FALSE); /* port */

	return 0;
}

static void player_profile_create_default_profiles_on_disk(
	void)
{
	long i;

	for (i = 0; i < NUMBER_OF_DEFAULT_PROFILES; i++)
	{
		struct player_profile_file_block block = {0};
		char full_path[MAXIMUM_FILENAME_LENGTH+1];
		struct file_reference file;
		boolean succeeded = FALSE;

		build_default_profile(&block.profile, i);

		_snprintf(full_path, MAXIMUM_FILENAME_LENGTH, "z:\\saved\\player_profiles\\default_profile\\%02d.sav", i);

		if (file_reference_create_from_path(&file, full_path, FALSE))
		{
			/* port: the file is rewritten at every launch; its input extension is kept */
			byte old_block[SAVED_GAME_FILE_BLOCK_SIZE];
			boolean have_old = FALSE;

			if (file_open(&file, FLAG(_permission_read_bit)))
			{
				if (file_read(&file, SAVED_GAME_FILE_BLOCK_SIZE, old_block))
				{
					have_old = TRUE;
					csmemcpy((byte *)&block + PLAYER_INPUT_REGION_OFFSET, old_block + PLAYER_INPUT_REGION_OFFSET,
						PLAYER_INPUT_REGION_SIZE);
				}
				file_close(&file);
			}
			saved_game_file_generate_checksum(&block.profile, sizeof(block.profile),
				&block.checksum);

			/* port: replaced whole, by the one writer of these files, and only when it would change (the
			game created the file again and wrote it at every launch, and an app ended there lost the input
			extension) */
			succeeded = (have_old && !csmemcmp(old_block, &block, sizeof(block))) ||
				saved_game_persist_replace_file(full_path, &block, sizeof(block));
		}

		if (!succeeded)
		{
			error(
				_error_silent,
				"failed to create/update default player profile file '" HOST_LOG_PRIVATE "' on disk",
				full_path);
		}
	}

	return;
}

static void player_profile_write(
	long player_profile_index,
	struct player_profile *profile,
	struct player_input_profile *input)
{
	match_vassert("c:\\halo\\SOURCE\\saved games\\player_profile.c", 0x2C0, profile || input, "profile");

	if (player_profile_globals.thread)
	{
		error(
			_error_silent,
			"waiting for asynchronous player profile io to finish...");
		while (!thread_has_exited(player_profile_globals.thread))
		{
		}
		dispose_thread(player_profile_globals.thread);
		player_profile_globals.thread = NULL;
	}

	player_profile_globals.write_request.player_profile_index = player_profile_index;
	player_profile_input_request.write_base = profile != NULL;
	player_profile_input_request.write_input = input != NULL;
	if (profile)
	{
		csmemcpy(
			&player_profile_globals.write_request.profile,
			profile,
			sizeof(struct player_profile));
	}
	if (input)
		player_profile_input_request.input = *input;

	/* port: the host waits for this write when the app is left (the thread says when it is done) */
	saved_game_persist_write_pending(TRUE);
	if (!create_thread(
		0,
		player_profile_write_thread_proc,
		&player_profile_globals.write_request,
		&player_profile_globals.thread))
	{
		saved_game_persist_note_failure();
		saved_game_persist_write_pending(FALSE);
	}

	return;
}
