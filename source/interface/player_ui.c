/*
PLAYER_UI.C

symbols in this file:
000CFC30 0020:
	_player_ui_dispose (0000)
000CFC50 0020:
	_player_ui_reset_single_player_local_player_controllers (0000)
000CFC70 0080:
	_player_ui_set_single_player_local_player_controller (0000)
000CFCF0 0050:
	_player_ui_get_single_player_local_player_controller (0000)
000CFD40 0030:
	_player_ui_get_single_player_local_player_from_controller (0000)
000CFD70 0050:
	_player_ui_local_player_joined_multiplayer_game (0000)
000CFDC0 0050:
	_player_ui_local_player_wants_to_play_multiplayer (0000)
000CFE10 0050:
	_player_ui_clear_multiplayer_autojoin_for_local_player (0000)
000CFE60 0030:
	_player_ui_autojoin_players_to_next_multiplayer_game (0000)
000CFE90 0020:
	_player_ui_clear_multiplayer_variant (0000)
000CFEB0 0060:
	_player_ui_get_active_player_profile (0000)
000CFF10 0030:
	_player_ui_get_active_player_profile_index (0000)
000CFF40 0050:
	_player_ui_get_last_single_player_level_played (0000)
000CFF90 0050:
	_player_ui_set_game_variant (0000)
000CFFE0 0050:
	_player_ui_game_variant_specified (0000)
000D0030 0050:
	_player_ui_rumble_disabled (0000)
000D0080 00a0:
	_player_ui_autolevel_enabled (0000)
000D0120 0040:
	_player_ui_get_path_to_local_player_profile_directory (0000)
000D0160 0060:
	_player_ui_remember_player1_profile (0000)
000D01C0 0040:
	_player_ui_get_player1_last_used_profile_index (0000)
000D0200 00b0:
	_player_ui_fast_setup_network_server (0000)
000D02B0 0050:
	_player_ui_edit_profile_is_default_profile (0000)
000D0300 0070:
	_player_ui_edit_profile_name_is_dirty (0000)
000D0370 0060:
	_player_ui_prompt_user_to_rename_edit_profile (0000)
000D03D0 0020:
	_player_ui_get_edit_player_profile (0000)
000D03F0 0020:
	_player_ui_get_edit_playlist_profile (0000)
000D0410 00f0:
	_player_ui_edit_profile_is_dirty (0000)
000D0500 0030:
	_player_ui_activate_all_solo_levels (0000)
000D0530 0050:
	_hud_message_to_all (0000)
000D0580 0010:
	_player0_look_pitch_is_inverted (0000)
000D0590 0020:
	_player0_joystick_set_is_normal (0000)
000D05B0 0040:
	_generate_default_player_profile (0000)
000D05F0 0210:
	_set_local_player_controls_from_player_profile (0000)
000D0800 0010:
	_clear_profile_edit_data (0000)
000D0810 0070:
	_reset_local_player_profile (0000)
000D0880 00a0:
	_player_ui_initialize (0000)
000D0920 00a0:
	_player_ui_clear_multiplayer_joins (0000)
000D09C0 0070:
	_player_ui_set_active_player_profile (0000)
000D0A30 00b0:
	_player_ui_begin_editing_profile (0000)
000D0AE0 01b0:
	_player_ui_save_profile (0000)
000D0C90 0010:
	_player_ui_end_editing_profile (0000)
000D0CA0 0070:
	_player0_look_invert_pitch (0000)
00270BDC 0019:
	??_C@_0BJ@DFIFBFHJ@invalid?5controller?5index?$AA@ (0000)
00270BF8 001b:
	??_C@_0BL@FPFMMDCA@invalid?5local?5player?5index?$AA@ (0000)
00270C14 0025:
	??_C@_0CF@DLLNKDKO@c?3?2halo?2SOURCE?2interface?2player_@ (0000)
00270C40 0050:
	??_C@_0FA@COKNKHJP@?$CIlocal_player_index?$DO?$DN0?$CJ?5?$CG?$CG?5?$CIloca@ (0000)
00270C90 0065:
	??_C@_0GF@IIJJCBPM@?$CIlocal_player_index?$DO?$DN0?$CJ?5?$CG?$CG?5?$CIloca@ (0000)
00270CF8 0008:
	??_C@_07IFGLIMJI@variant?$AA@ (0000)
00270D00 002f:
	??_C@_0CP@JOJHLPFO@player?51?5has?5no?5active?5player?5pr@ (0000)
00270D30 006a:
	??_C@_0GK@DKOJLEOE@failed?5to?5load?5network?5pregame?5s@ (0000)
00270D9C 002d:
	??_C@_0CN@JHOFCMHM@failed?5to?5initiate?5a?5multiplayer@ (0000)
00270DD0 0056:
	??_C@_0FG@FFFNJFPJ@ui?2shell?2main_menu?2multiplayer_t@ (0000)
00270E28 002a:
	??_C@_0CK@FMHFAECE@unknown?5saved?5game?5file?5type?5bei@ (0000)
00270E54 0028:
	??_C@_0CI@CHDBALJG@not?5currently?5editing?5a?5saved?5ga@ (0000)
00270E7C 0022:
	??_C@_0CC@KDPBKPKM@unknown?5profile?5type?5being?5edite@ (0000)
00270EA0 0008:
	??_C@_07LNMDFKEJ@profile?$AA@ (0000)
00270EA8 0035:
	??_C@_0DF@EJKBCKFH@failed?5to?5retrieve?5player?5profil@ (0000)
00270EE0 0037:
	??_C@_0DH@HABNMGLM@failed?5to?5retrieve?5playlist?5prof@ (0000)
00270F18 001f:
	??_C@_0BP@IGBDNJOH@invalid?5profile?5index?5?$CI?$CD?$CF08lX?$CJ?$AA@ (0000)
00270F38 0032:
	??_C@_0DC@OODOEIMJ@?$CD?$CD?$CD?5WARNING?3?5saving?5over?5a?5defau@ (0000)
00270F70 0049:
	??_C@_0EJ@JACFDNDO@cannot?5save?5over?5default?5profile@ (0000)
00270FBC 0027:
	??_C@_0CH@HGHAKCCE@failed?5to?5save?5renamed?5profile?5t@ (0000)
00270FE8 0046:
	??_C@_0EG@JJOABCL@?$CD?$CD?$CD?5WARNING?3?5saving?5player?5profi@ (0000)
00271030 0036:
	??_C@_0DG@JHHBBKEF@failed?5to?5save?5profile?5because?5w@ (0000)
00271068 001e:
	??_C@_0BO@KMODNFHM@ui?2shell?2strings?2temp_strings?$AA@ (0000)
002FD5A4 0004:
	_player1_last_used_profile_index (0000)
00453D00 0230:
	_player_ui_globals (0000)
00453F30 0100:
	_player1_profile_path (0000)
*/

/* ---------- headers */

#include "cseries/cseries.h"
#include "cseries/errors.h"
#include "game/game.h"
#include "game/game_engine.h"
#include "game/players.h"
#include "text/unicode.h"
#include "text/text_group.h"
#include "input/input.h"
#include "input/input_abstraction.h"
#include "interface/hud_messaging.h"
#include "memory/data.h"
#include "networking/network_game_globals.h"
#include "saved games/player_profile.h"
#include "player_input_profile.h"
#include "saved games/playlist_profile.h"
#include "saved games/saved_game_files.h"
#include "interface/ui_widget.h"
#include "interface/virtual_keyboard.h"
#include "main/main.h"
#include "tag_files/tag_groups.h"
#include "player_ui.h"

/* ---------- constants */

enum
{
	_variant_is_system_default_bit = 0
};

/* ---------- macros */

/* ---------- structures */

struct player_ui_local_player
{
	struct player_profile profile;
	long active_profile_index;
	boolean prejoined_multiplayer;
};

/* port: the input settings of the profile being edited, beside the 0x30-byte record */
static struct
{
	struct player_input_profile current;
	struct player_input_profile original;
} player_ui_edit_input;

union player_ui_edit_profile_data
{
	struct player_profile player;
	struct game_variant variant;
};

struct player_ui_edit_profile
{
	union player_ui_edit_profile_data current;
	union player_ui_edit_profile_data original;
};

struct player_ui_globals
{
	struct player_ui_local_player local_players[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
	boolean multiplayer_autojoin[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
	short single_player_controller[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
	struct game_variant multiplayer_variant;
	boolean multiplayer_variant_specified;
	long edit_profile_index;
	struct player_ui_edit_profile edit_profile;
	boolean initialized;
};

typedef char player_profile_size_assert[
	sizeof(struct player_profile) == 0x30 ? 1 : -1];
typedef char player_ui_edit_profile_size_assert[
	sizeof(struct player_ui_edit_profile) == 0xD0 ? 1 : -1];
typedef char player_ui_globals_size_assert[
	sizeof(struct player_ui_globals) == 0x230 ? 1 : -1];

/* ---------- prototypes */

static void generate_default_player_profile(
	struct player_profile *profile);
static void reset_local_player_profile(
	short local_player_index);
static void clear_profile_edit_data(
	void);
static void player_ui_remember_profile_path(
	short local_player_index);
static void player_ui_set_edit_profile_index(
	long profile_index);

/* ---------- globals */

static long player1_last_used_profile_index = NONE;
struct player_ui_globals player_ui_globals = { 0 };
/* port: the PC options (game_engine.h) of the gametype being edited, as
edit_profile's variant, and of the multiplayer gametype */
static struct
{
	struct game_variant_options original;
	struct game_variant_options current;
} player_ui_edit_options;
static struct game_variant_options player_ui_multiplayer_options;
static char player1_profile_path[0x100] = { 0 };

/* ---------- public code */

static void generate_default_player_profile(
	struct player_profile *profile)
{
	match_vassert("c:\\halo\\SOURCE\\interface\\player_ui.c", 0x369, profile, "profile");
	csmemset(profile, 0, sizeof(*profile));
	profile->primary_color_index = NONE;
	profile->controller_settings.button_preset = _button_preset_standard;
	profile->controller_settings.joystick_preset = _joystick_preset_standard;

	return;
}

static void reset_local_player_profile(
	short local_player_index)
{
	generate_default_player_profile(&player_ui_globals.local_players[local_player_index].profile);
	player_ui_globals.local_players[local_player_index].active_profile_index = NONE;
	player_ui_globals.single_player_controller[local_player_index] = NONE;

	return;
}

void player_ui_dispose(
	void)
{
	csmemset(&player_ui_globals, 0, sizeof(player_ui_globals));
	return;
}

void player_ui_initialize(
	void)
{
	long local_player_index;

	csmemset(&player_ui_globals, 0, sizeof(player_ui_globals));
	for (local_player_index = 0; local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_player_index++)
	{
		reset_local_player_profile((short)local_player_index);
	}
	player_ui_globals.edit_profile_index = NONE;
	player_ui_globals.initialized = TRUE;
	return;
}

void player_ui_clear_multiplayer_joins(
	void)
{
	long local_player_index;

	for (local_player_index = 0; local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_player_index++)
	{
		reset_local_player_profile((short)local_player_index);
		player_ui_globals.local_players[local_player_index].prejoined_multiplayer = FALSE;
		player_ui_globals.multiplayer_autojoin[local_player_index] = FALSE;
	}
	return;
}

void player_ui_reset_single_player_local_player_controllers(
	void)
{
	csmemset(
		player_ui_globals.single_player_controller,
		NONE,
		sizeof(player_ui_globals.single_player_controller));
	return;
}

short player_ui_get_single_player_local_player_from_controller(
	short controller_index)
{
	short local_player_index;
	short result;

	result = NONE;
	for (local_player_index = 0; local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_player_index++)
	{
		if (player_ui_globals.single_player_controller[local_player_index] == controller_index)
		{
			result = local_player_index;
			break;
		}
	}
	return result;
}

void player_ui_autojoin_players_to_next_multiplayer_game(
	void)
{
	player_ui_globals.local_players[0].prejoined_multiplayer = player_ui_globals.multiplayer_autojoin[0];
	player_ui_globals.local_players[1].prejoined_multiplayer = player_ui_globals.multiplayer_autojoin[1];
	player_ui_globals.local_players[2].prejoined_multiplayer = player_ui_globals.multiplayer_autojoin[2];
	player_ui_globals.local_players[3].prejoined_multiplayer = player_ui_globals.multiplayer_autojoin[3];
	return;
}

void player_ui_clear_multiplayer_variant(
	void)
{
	player_ui_globals.multiplayer_variant_specified = FALSE;
	game_connection_set(_game_connection_local);
	game_engine_dispose();
	game_set_game_variant(NULL);
	return;
}

long player_ui_get_active_player_profile_index(
	short local_player_index)
{
	long result;

	player_ui_apply_pending_saved_game_file_deletions();
	if (local_player_index >= 0 && local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS)
		result = player_ui_globals.local_players[local_player_index].active_profile_index;
	else
		result = NONE;
	return result;
}

struct player_profile *player_ui_get_edit_player_profile(
	void)
{
	struct player_profile *result;

	if (saved_game_file_get_type(player_ui_globals.edit_profile_index) == _saved_game_file_type_player_profile)
		result = &player_ui_globals.edit_profile.current.player;
	else
		result = NULL;
	return result;
}

struct player_input_profile *player_ui_get_edit_player_input(
	void)
{
	if (saved_game_file_get_type(player_ui_globals.edit_profile_index) == _saved_game_file_type_player_profile)
		return &player_ui_edit_input.current;
	return NULL;
}

struct game_variant *player_ui_get_edit_playlist_profile(
	void)
{
	struct game_variant *result;

	if (saved_game_file_get_type(player_ui_globals.edit_profile_index) == _saved_game_file_type_game_variant)
		result = &player_ui_globals.edit_profile.current.variant;
	else
		result = NULL;
	return result;
}

/* port: the PC options of the gametype being edited (game_engine.h) */
struct game_variant_options *player_ui_get_edit_playlist_options(
	void)
{
	return player_ui_get_edit_playlist_profile() ? &player_ui_edit_options.current : NULL;
}

boolean player_ui_edit_profile_is_dirty(
	void)
{
	boolean result;
	word original_flags, current_flags;

	result = FALSE;

	if (player_ui_globals.edit_profile_index != NONE)
	{
		switch (saved_game_file_get_type(player_ui_globals.edit_profile_index))
		{
			case _saved_game_file_type_player_profile:
			{
				original_flags = player_ui_globals.edit_profile.original.player.flags;
				current_flags = player_ui_globals.edit_profile.current.player.flags;

				player_ui_globals.edit_profile.original.player.flags = 0;
				player_ui_globals.edit_profile.current.player.flags = 0;
				if (csmemcmp(
					&player_ui_globals.edit_profile.original.player,
					&player_ui_globals.edit_profile.current.player,
					sizeof(struct player_profile)))
				{
					result = TRUE;
				}
				if (csmemcmp(&player_ui_edit_input.original, &player_ui_edit_input.current,
					sizeof(player_ui_edit_input.current)))
				{
					result = TRUE;
				}
				player_ui_globals.edit_profile.current.player.flags = current_flags;
				player_ui_globals.edit_profile.original.player.flags = original_flags;
				break;
			}

			case _saved_game_file_type_game_variant:
			{
				original_flags = player_ui_globals.edit_profile.original.variant.flags;
				current_flags = player_ui_globals.edit_profile.current.variant.flags;

				player_ui_globals.edit_profile.original.variant.flags = 0;
				player_ui_globals.edit_profile.current.variant.flags = 0;
				if (csmemcmp(
					&player_ui_globals.edit_profile.original.variant,
					&player_ui_globals.edit_profile.current.variant,
					sizeof(struct game_variant)) ||
					/* port: and its PC options */
					csmemcmp(&player_ui_edit_options.original, &player_ui_edit_options.current,
						sizeof(struct game_variant_options)))
				{
					result = TRUE;
				}
				player_ui_globals.edit_profile.original.variant.flags = original_flags;
				player_ui_globals.edit_profile.current.variant.flags = current_flags;
				break;
			}

			default:
				error(_error_silent, "unknown profile type being edited");
				break;
		}
	}

	return result;
}

/* port_config.c's */
const char *config_string(const char *name);
void platform_log(char const *format, ...);

int config_boolean(const char *name);

/* port: debug.profile_controls gives a level started without a menu (the console's map_name) the controls of the
last profile used, as the menu's New Game would: look sensitivity, inverted look and the button layout. The
profile is copied without its index, so no profile file is written by the level.
debug.scripted_run_saves does the same and keeps the index: the level then plays as that profile's game, so its
checkpoints become the profile's saved game (a measurement of saving on a device nobody plays). */
void player_ui_port_apply_last_profile_controls(
	void)
{
	static long previous_time = -1;
	long now = game_time_get();
	struct player_profile profile;
	long index;

	boolean as_the_profile = config_boolean("debug.scripted_run_saves");

	if (!config_boolean("debug.profile_controls") && !as_the_profile)
		return;
	/* (once a level: when the game time has gone back, to its start or a revert's) */
	if (now >= previous_time && previous_time >= 0)
	{
		previous_time = now;
		return;
	}
	player_ui_apply_pending_saved_game_file_deletions();
	previous_time = now;
	if (player_ui_globals.local_players[0].active_profile_index != NONE)
		return;
	index = player_ui_get_player1_last_used_profile_index();
	if (index == NONE || !player_profile_get(index, &profile))
	{
		platform_log("debug.profile_controls: no last-used profile to take the controls from");
		return;
	}
	player_ui_set_active_player_profile(0, as_the_profile ? index : NONE, &profile);
	if (as_the_profile)
		platform_log("debug.scripted_run_saves: playing as the last-used profile (%ld); its saved game will be replaced", index);
	platform_log("debug.profile_controls: controls from the last-used profile: look sensitivity %d, invert look %d, "
		"button preset %d, joystick preset %d", (int)profile.controller_settings.look_sensitivity,
		(int)profile.controller_settings.invert_look, (int)profile.controller_settings.button_preset,
		(int)profile.controller_settings.joystick_preset);
}

boolean player0_look_pitch_is_inverted(
	void)
{
	static short logged_answer = NONE;
	boolean profile_inverted = player_ui_globals.local_players[0].profile.controller_settings.invert_look;
	boolean result = profile_inverted;
	/* port: on foot in HEAD mode the head pitches the look, so a10's inversion test (taken on foot) means nothing; answering "inverted" makes tutorial_setup skip it without saving the profile. Seats that keep the stick's pitch (Task 7d) still use the profile's own setting, which this doesn't change */
	const char *stereo = config_string("display.stereo");

	if (stereo && (!strcmp(stereo, "head") || !strcmp(stereo, "side_by_side")))
	{
		result = TRUE;
	}
	if (logged_answer != (short)result)
	{
		logged_answer = (short)result;
		platform_log("player0_look_pitch_is_inverted: display.stereo %s, profile invert_look %d, answering %d",
			stereo ? stereo : "(none)", (int)profile_inverted, (int)result);
	}

	return result;
}

boolean player0_joystick_set_is_normal(
	void)
{
	return player_ui_globals.local_players[0].profile.controller_settings.joystick_preset == _joystick_preset_standard ||
		player_ui_globals.local_players[0].profile.controller_settings.joystick_preset == _joystick_preset_south_paw;
}

void player_ui_end_editing_profile(
	void)
{
	clear_profile_edit_data();

	return;
}

boolean player_ui_local_player_wants_to_play_multiplayer(
	short local_player_index)
{
	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 167, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	return player_ui_globals.local_players[local_player_index].prejoined_multiplayer;
}

void player_ui_clear_multiplayer_autojoin_for_local_player(
	short local_player_index)
{
	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 175, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	player_ui_globals.local_players[local_player_index].prejoined_multiplayer = FALSE;
	return;
}

short player_ui_get_last_single_player_level_played(
	short local_player_index)
{
	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 265, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	return player_ui_globals.local_players[local_player_index].profile.last_single_player_map_played;
}

short player_ui_get_single_player_local_player_controller(
	short local_player_index)
{
	match_vassert("c:\\halo\\SOURCE\\interface\\player_ui.c", 132,
		(local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS),
		"invalid local player index");

	return player_ui_globals.single_player_controller[local_player_index];
}

void player_ui_local_player_joined_multiplayer_game(
	short local_player_index)
{
	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 157, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	player_ui_globals.local_players[local_player_index].prejoined_multiplayer = TRUE;
	player_ui_globals.multiplayer_autojoin[local_player_index] = TRUE;
	return;
}

/* port: the local player out of this game and the next (a split screen
player who quit: player_ui_autojoin_players_to_next_multiplayer_game would
join them again) */
void player_ui_local_player_left_multiplayer_game(
	short local_player_index)
{
	if (local_player_index < 0 || local_player_index >= MAXIMUM_NUMBER_OF_LOCAL_PLAYERS)
		return;
	player_ui_globals.local_players[local_player_index].prejoined_multiplayer = FALSE;
	player_ui_globals.multiplayer_autojoin[local_player_index] = FALSE;
	return;
}

boolean player_ui_rumble_disabled(
	short local_player_index)
{
	if (local_player_index == NONE)
		return FALSE;

	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 305, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	return player_ui_globals.local_players[local_player_index].profile.controller_settings.vibration_disabled;
}

boolean player_ui_ingame_help_disabled(
	short controller_index)
{
	short local_player_index;

	if (controller_index == NONE)
		return FALSE;

	if (network_game_is_active())
		local_player_index = controller_index;
	else
		local_player_index = player_ui_get_single_player_local_player_from_controller(controller_index);

	if (local_player_index == NONE)
		return FALSE;

	assert((local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	return player_ui_globals.local_players[local_player_index].profile.controller_settings.ingame_help_disabled;
}

boolean player_ui_get_path_to_local_player_profile_directory(
	short local_player_index,
	char *path)
{
	player_ui_apply_pending_saved_game_file_deletions();
	if (local_player_index >= 0 && local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS)
		return player_profile_get_enclosing_directory_path(
			player_ui_globals.local_players[local_player_index].active_profile_index,
			path);
	return FALSE;
}

void player_ui_get_active_player_profile(
	short local_player_index,
	void *profile)
{
	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 238, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS) && (profile != NULL));

	player_ui_apply_pending_saved_game_file_deletions();
	csmemcpy(profile, &player_ui_globals.local_players[local_player_index].profile, 0x30);
	return;
}

void player_ui_activate_all_solo_levels(
	void)
{
	long level_index;

	level_index = 0;
	do
	{
		player_ui_globals.local_players[0].profile.single_player_map_flags[level_index] |= 0xf;
	}
	while (++level_index < 10);

	player_ui_apply_pending_saved_game_file_deletions();
	if (player_ui_globals.local_players[0].active_profile_index != NONE)
		player_profile_save(
			player_ui_globals.local_players[0].active_profile_index,
			&player_ui_globals.local_players[0].profile);
	return;
}

void player_ui_set_game_variant(
	struct game_variant *variant)
{
	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 273, variant);

	csmemcpy(&player_ui_globals.multiplayer_variant, variant, sizeof(*variant));
	player_ui_globals.multiplayer_variant_specified = TRUE;
	/* port: its PC options, the defaults until they are given */
	game_variant_options_default(variant, &player_ui_multiplayer_options);
	return;
}

/* port: forgets a specified multiplayer gametype, so the next map starts with the default */
void player_ui_clear_game_variant(
	void)
{
	player_ui_globals.multiplayer_variant_specified = FALSE;
}

/* port: the PC options of the multiplayer gametype (player_ui_set_game_variant's) */
void player_ui_set_game_variant_options(
	struct game_variant_options const *options)
{
	player_ui_multiplayer_options = *options;
}

struct game_variant_options const *player_ui_get_game_variant_options(
	void)
{
	return &player_ui_multiplayer_options;
}

boolean player_ui_game_variant_specified(
	struct game_variant *variant)
{
	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 284, variant);

	if (player_ui_globals.multiplayer_variant_specified)
		csmemcpy(variant, &player_ui_globals.multiplayer_variant, sizeof(*variant));
	return player_ui_globals.multiplayer_variant_specified;
}

void player_ui_set_single_player_local_player_controller(
	short local_player_index,
	short controller_index)
{
	match_vassert("c:\\halo\\SOURCE\\interface\\player_ui.c", 119,
		(local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS),
		"invalid local player index");
	match_vassert("c:\\halo\\SOURCE\\interface\\player_ui.c", 121,
		(controller_index>=0) && (controller_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS),
		"invalid controller index");

	player_ui_globals.single_player_controller[local_player_index] = controller_index;
	return;
}

long player_ui_get_player1_last_used_profile_index(
	void)
{
	player_ui_apply_pending_saved_game_file_deletions();
	if (!player1_profile_path[0])
		saved_game_file_retrieve_player1_last_used_profile_directory(
			player1_profile_path);
	/* port: the index is a cache of the profile's directory path: after the saved games were listed again it is NONE
	and found by the path here */
	if (player1_profile_path[0] && player1_last_used_profile_index == NONE)
	{
		player1_last_used_profile_index = saved_game_file_find_profile_index_for_directory_path(
			player1_profile_path, _saved_game_file_type_player_profile);
	}
	return player1_last_used_profile_index;
}

void player_ui_fast_setup_network_server(
	void)
{
	ui_widgets_close_all();
	dispose_global_network_game_server();
	dispose_global_network_game_client();
	game_connection_set(_game_connection_local);
	main_set_multiplayer_map_name("");
	player_ui_globals.multiplayer_variant_specified = FALSE;
	/* port: the pregame screen the menus open (the port's lobby with its
	menus loaded, as ui_widget.c opens it), not ui.map's by name */
	if (ui_widget_load_by_name_or_tag(
		pc_menus_screen("ui\\shell\\main_menu\\multiplayer_type_select\\connected\\pregame\\connected_pregame_screen"),
		NONE,
		NULL,
		NONE,
		NONE,
		NONE,
		NONE))
	{
		game_engine_playlist_initialize();
		network_game_accept_remote_connections(TRUE);
		if (create_global_network_game_server() && create_global_network_game_client())
		{
			game_engine_playlist_begin();
			game_connection_set(_game_connection_network_server);
			return;
		}

		dispose_global_network_game_server();
		dispose_global_network_game_client();
		network_game_accept_remote_connections(FALSE);
		error(_error_silent, "failed to initiate a multiplayer game server");
		main_goto_main_menu();
		return;
	}

	error(
		_error_silent,
		"failed to load network pregame screen... maybe you ran this from some place other than the game shell UI?");
	main_goto_main_menu();
	return;
}

boolean player_ui_edit_profile_is_default_profile(
	void)
{
	boolean result;

	result = FALSE;
	if (player_ui_globals.edit_profile_index != NONE)
	{
		long type = saved_game_file_get_type(player_ui_globals.edit_profile_index);

		if (type>=0 && type<=_saved_game_file_type_game_variant)
			result = TEST_FLAG(player_ui_globals.edit_profile_index, _saved_game_file_index_read_only_bit);
		else
			error(_error_silent, "unknown saved game file type being edited");
	}

	return result;
}

void player_ui_remember_player1_profile(
	boolean save)
{
	player_ui_apply_pending_saved_game_file_deletions();
	if (player1_last_used_profile_index != player_ui_globals.local_players[0].active_profile_index)
	{
		if (player_ui_globals.local_players[0].active_profile_index==NONE ||
			!player_profile_get_enclosing_directory_path(
				player_ui_globals.local_players[0].active_profile_index,
				player1_profile_path))
		{
			error(_error_silent, "player 1 has no active player profile assigned");
		}

		player1_last_used_profile_index = player_ui_globals.local_players[0].active_profile_index;
	}

	if (save && player1_profile_path[0])
		saved_game_file_remember_player1_last_used_profile_directory(
			player1_profile_path);

	return;
}

long player_ui_get_edit_profile_index(
	void)
{
	return player_ui_globals.edit_profile_index;
}

void player_ui_begin_editing_profile(
	long profile_index)
{
	long type;

	player_ui_globals.edit_profile_index = NONE;
	type = saved_game_file_get_type(profile_index);

	switch (type)
	{
		case _saved_game_file_type_player_profile:
			if (player_profile_get(
				profile_index,
				&player_ui_globals.edit_profile.original.player))
			{
				csmemcpy(
					&player_ui_globals.edit_profile.current.player,
					&player_ui_globals.edit_profile.original.player,
					sizeof(struct player_profile));
				player_profile_get_input(profile_index, &player_ui_edit_input.original);
				player_ui_edit_input.current = player_ui_edit_input.original;
			}
			else
			{
				error(_error_silent, "failed to retrieve player profile #%08lX for editing", profile_index);
				return;
			}
			break;

		case _saved_game_file_type_game_variant:
			if (playlist_profile_get(
				profile_index,
				&player_ui_globals.edit_profile.original.variant))
			{
				csmemcpy(
					&player_ui_globals.edit_profile.current.variant,
					&player_ui_globals.edit_profile.original.variant,
					sizeof(struct game_variant));
				/* port: and its PC options */
				playlist_profile_get_options(profile_index, &player_ui_edit_options.original);
				player_ui_edit_options.current = player_ui_edit_options.original;
			}
			else
			{
				error(_error_silent, "failed to retrieve playlist profile #%08lX for editing", profile_index);
				return;
			}
			break;

		default:
			error(_error_silent, "invalid profile index (#%08lX)", profile_index);
			return;
	}

	player_ui_set_edit_profile_index(profile_index);
	return;
}

/* port: the copy being edited was read when the editor opened, and a game left running behind the menus (co-op or
multiplayer, which do not pause) can reach or finish a level meanwhile. Those writes go to the file and to the record of
each local player on the profile (player_profile_save_last_level_played, player_profile_save_level_completed,
player_ui_activate_all_solo_levels); the editor never changes the progress fields, so they come from those records here,
or the save would put the older progress back on disk. */
static void player_ui_merge_profile_progress(
	void)
{
	struct player_profile *edited = &player_ui_globals.edit_profile.current.player;
	struct player_profile const *opened = &player_ui_globals.edit_profile.original.player;
	short local_player_index;
	long level_index;

	player_ui_apply_pending_saved_game_file_deletions();
	for (local_player_index = 0; local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_player_index++)
	{
		struct player_profile const *live = &player_ui_globals.local_players[local_player_index].profile;

		if (player_ui_globals.local_players[local_player_index].active_profile_index !=
			player_ui_globals.edit_profile_index)
		{
			continue;
		}
		for (level_index = 0; level_index < NUMBER_OF_SINGLE_PLAYER_LEVELS; level_index++)
			edited->single_player_map_flags[level_index] |= live->single_player_map_flags[level_index];
		if (live->last_single_player_map_played != opened->last_single_player_map_played)
			edited->last_single_player_map_played = live->last_single_player_map_played;
	}
	return;
}

boolean player_ui_save_profile(
	void)
{
	boolean result = FALSE;
	char directory_path[256];

	switch (saved_game_file_get_type(player_ui_globals.edit_profile_index))
	{
		case _saved_game_file_type_player_profile:
			if (TEST_FLAG(
				player_ui_globals.edit_profile_index,
				_saved_game_file_index_read_only_bit))
			{
				error(_error_silent, "### WARNING: saving over a default player profile");
			}

			if (!player_ui_edit_profile_is_dirty())
			{
				error(_error_silent, "### WARNING: saving player profile even though it hasn't been changed");
			}

			player_ui_merge_profile_progress();
			player_profile_save_with_input(
				player_ui_globals.edit_profile_index,
				&player_ui_globals.edit_profile.current.player,
				&player_ui_edit_input.current);
			player_ui_apply_pending_saved_game_file_deletions();
			/* port: a local player on this profile plays with the saved values from now on: its input settings and
			its record, whose controller settings drive the look and buttons (set_local_player_controls_from_player_profile)
			and which a finished or newly reached level writes back to the file (player_profile_save_last_level_played,
			player_profile_save_level_completed). A record left as it was activated put the old controller settings
			back on disk at the next level. */
			{
				short local_player_index;

				for (local_player_index = 0; local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_player_index++)
				{
					if (player_ui_globals.local_players[local_player_index].active_profile_index ==
						player_ui_globals.edit_profile_index)
					{
						player_input_profile_set_local_player(local_player_index, &player_ui_edit_input.current);
						player_ui_update_active_player_profile_record(local_player_index,
							player_ui_globals.edit_profile_index, &player_ui_globals.edit_profile.current.player);
					}
				}
			}
			result = TRUE;
			break;

		case _saved_game_file_type_game_variant:
			if (!player_ui_edit_profile_is_dirty())
			{
				error(_error_silent, "### WARNING: saving player profile even though it hasn't been changed");
			}

			if (TEST_FLAG(
				player_ui_globals.edit_profile_index,
				_saved_game_file_index_read_only_bit))
			{
				if (ustrncmp(
					player_ui_globals.edit_profile.current.variant.human_readable_game_description,
					player_ui_globals.edit_profile.original.variant.human_readable_game_description,
					NUMBEROF(player_ui_globals.edit_profile.current.variant.human_readable_game_description)))
				{
					long new_profile_index;

					SET_FLAG(
						player_ui_globals.edit_profile.current.variant.flags,
						_variant_is_system_default_bit,
						FALSE);
					new_profile_index = playlist_profile_new(
						0,
						player_ui_globals.edit_profile.current.variant.human_readable_game_description);
					if (new_profile_index != NONE)
					{
						playlist_profile_save_with_options(
							new_profile_index,
							&player_ui_globals.edit_profile.current.variant,
							&player_ui_edit_options.current);
						player_ui_set_edit_profile_index(new_profile_index);
						if (saved_game_file_get_path_to_enclosing_directory(
							new_profile_index,
							directory_path))
						{
							saved_game_file_remember_last_used_multiplayer_variant_directory(
								directory_path);
						}
						result = TRUE;
					}
					else
					{
						error(_error_silent, "failed to save renamed profile to disk");
					}
				}
				else
				{
					error(
						_error_silent,
						"cannot save over default profiles; must rename and save-as a new profile");
				}
			}
			else
			{
				playlist_profile_save_with_options(
					player_ui_globals.edit_profile_index,
					&player_ui_globals.edit_profile.current.variant,
					&player_ui_edit_options.current);
				if (saved_game_file_get_path_to_enclosing_directory(
					player_ui_globals.edit_profile_index,
					directory_path))
				{
					saved_game_file_remember_last_used_multiplayer_variant_directory(
						directory_path);
				}
				result = TRUE;
			}
			break;

		default:
			error(_error_silent, "failed to save profile because we are not editing one");
			break;
	}

	clear_profile_edit_data();

	return result;
}

boolean player_ui_autolevel_enabled(
	short controller_index)
{
	short local_player_index;

	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 320, (controller_index>=0) && (controller_index<MAXIMUM_GAMEPADS));

	if (network_game_is_active())
		local_player_index = controller_index;
	else
		local_player_index = player_ui_get_single_player_local_player_from_controller(controller_index);

	if (local_player_index == NONE)
		return FALSE;

	match_assert("c:\\halo\\SOURCE\\interface\\player_ui.c", 340, (local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	return player_ui_globals.local_players[local_player_index].profile.controller_settings.autocenter;
}

boolean player_ui_edit_profile_name_is_dirty(
	void)
{
	boolean result;

	result = FALSE;
	if (player_ui_globals.edit_profile_index != NONE)
	{
		long type = saved_game_file_get_type(player_ui_globals.edit_profile_index);

		switch (type)
		{
			case _saved_game_file_type_player_profile:
				if (ustrncmp(
					player_ui_globals.edit_profile.current.player.player_name,
					player_ui_globals.edit_profile.original.player.player_name,
					12)!=0)
				{
					result = TRUE;
				}
				break;

			case _saved_game_file_type_game_variant:
				if (ustrncmp(
					player_ui_globals.edit_profile.current.variant.human_readable_game_description,
					player_ui_globals.edit_profile.original.variant.human_readable_game_description,
					12)!=0)
				{
					result = TRUE;
				}
				break;

			default:
				error(_error_silent, "unknown saved game file type being edited");
				break;
		}
	}
	else
	{
		error(_error_silent, "not currently editing a saved game file");
	}

	return result;
}

boolean player_ui_prompt_user_to_rename_edit_profile(
	void)
{
	boolean result;

	result = FALSE;
	if (player_ui_globals.edit_profile_index != NONE)
	{
		long type = saved_game_file_get_type(player_ui_globals.edit_profile_index);

		switch (type)
		{
			case _saved_game_file_type_player_profile:
				result = virtual_keyboard_launch(
					player_ui_globals.edit_profile.current.player.player_name,
					sizeof(player_ui_globals.edit_profile.current.player.player_name),
					10);
				break;

			case _saved_game_file_type_game_variant:
				result = virtual_keyboard_launch(
					player_ui_globals.edit_profile.current.variant.human_readable_game_description,
					sizeof(player_ui_globals.edit_profile.current.variant.human_readable_game_description),
					10);
				break;

			default:
				error(_error_silent, "unknown saved game file type being edited");
				break;
		}
	}
	else
	{
		error(_error_silent, "not currently editing a saved game file");
	}

	return result;
}

/* ---------- private code */

static void hud_message_to_all(
	wchar_t const *message)
{
	struct data_iterator iterator;
	struct player_datum *player;

	data_iterator_new(&iterator, player_data);
	while ((player = (struct player_datum *)data_iterator_next(&iterator)) != NULL)
	{
		short local_player_index = player->local_player_index;

		if (local_player_index != NONE)
			hud_print_message(local_player_index, message);
	}

	return;
}

static void set_local_player_controls_from_player_profile(
	short local_player_index)
{
	struct game_input_preferences preferences = { 0 };
	real pitch_rate_table[NUMBER_OF_LOOK_SENSITIVITY_SETTINGS] =
	{
		40.0f, 50.0f, 60.0f, 70.0f, 80.0f,
		90.0f, 100.0f, 110.0f, 120.0f, 130.0f
	};
	real yaw_rate_table[NUMBER_OF_LOOK_SENSITIVITY_SETTINGS] =
	{
		80.0f, 100.0f, 120.0f, 140.0f, 160.0f,
		180.0f, 200.0f, 220.0f, 240.0f, 260.0f
	};
	struct player_profile_controller_settings *controls;
	long look_sensitivity;
	long yaw_index;
	short pitch_index;
	short controller_index;

	match_assert(
		"c:\\halo\\SOURCE\\interface\\player_ui.c",
		0x396,
		(local_player_index>=0) && (local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS));

	controls = &player_ui_globals.local_players[local_player_index].profile.controller_settings;
	look_sensitivity = controls->look_sensitivity;
	yaw_index = look_sensitivity - 1;
	if (look_sensitivity - 1 < 0)
	{
		pitch_index = 0;
	}
	else
	{
		if (yaw_index > NUMBER_OF_LOOK_SENSITIVITY_SETTINGS - 1)
			pitch_index = NUMBER_OF_LOOK_SENSITIVITY_SETTINGS - 1;
		else
			pitch_index = (short)yaw_index;
	}

	if (yaw_index < 0)
	{
		yaw_index = 0;
	}
	else
	{
		if (yaw_index > NUMBER_OF_LOOK_SENSITIVITY_SETTINGS - 1)
			yaw_index = NUMBER_OF_LOOK_SENSITIVITY_SETTINGS - 1;
	}

	preferences.pitch_rate = pitch_rate_table[pitch_index];
	preferences.yaw_rate = yaw_rate_table[(short)yaw_index];
	preferences.joystick_controls = controls->joystick_preset > _joystick_preset_legacy_south_paw ?
		_joystick_preset_legacy_south_paw : controls->joystick_preset;

	switch (controls->button_preset)
	{
		/* port: a preset this build does not know (a later build's) gets
		the standard buttons, not none, which moved start and back and
		stopped the game (input_abstraction_update_local_player_preferences) */
		default:
		case _button_preset_standard:
			preferences.game_control_to_xbox_buttons[0] = _gamepad_analog_button_a;
			preferences.game_control_to_xbox_buttons[1] = _gamepad_analog_button_black;
			preferences.game_control_to_xbox_buttons[2] = _gamepad_analog_button_x;
			preferences.game_control_to_xbox_buttons[3] = _gamepad_analog_button_y;
			preferences.game_control_to_xbox_buttons[4] = _gamepad_analog_button_b;
			preferences.game_control_to_xbox_buttons[5] = _gamepad_analog_button_white;
			preferences.game_control_to_xbox_buttons[6] = _gamepad_analog_button_left_trigger;
			preferences.game_control_to_xbox_buttons[7] = _gamepad_analog_button_right_trigger;
			preferences.game_control_to_xbox_buttons[8] = _gamepad_binary_button_start;
			preferences.game_control_to_xbox_buttons[9] = _gamepad_binary_button_back;
			preferences.game_control_to_xbox_buttons[10] = _gamepad_binary_button_left_thumb;
			preferences.game_control_to_xbox_buttons[11] = _gamepad_binary_button_right_thumb;
			break;

		case _button_preset_swap_triggers:
			preferences.game_control_to_xbox_buttons[0] = _gamepad_analog_button_a;
			preferences.game_control_to_xbox_buttons[1] = _gamepad_analog_button_black;
			preferences.game_control_to_xbox_buttons[2] = _gamepad_analog_button_x;
			preferences.game_control_to_xbox_buttons[3] = _gamepad_analog_button_y;
			preferences.game_control_to_xbox_buttons[4] = _gamepad_analog_button_b;
			preferences.game_control_to_xbox_buttons[5] = _gamepad_analog_button_white;
			preferences.game_control_to_xbox_buttons[6] = _gamepad_analog_button_right_trigger;
			preferences.game_control_to_xbox_buttons[7] = _gamepad_analog_button_left_trigger;
			preferences.game_control_to_xbox_buttons[8] = _gamepad_binary_button_start;
			preferences.game_control_to_xbox_buttons[9] = _gamepad_binary_button_back;
			preferences.game_control_to_xbox_buttons[10] = _gamepad_binary_button_left_thumb;
			preferences.game_control_to_xbox_buttons[11] = _gamepad_binary_button_right_thumb;
			break;

		case _button_preset_swap_a_and_left_trigger:
			preferences.game_control_to_xbox_buttons[0] = _gamepad_analog_button_left_trigger;
			preferences.game_control_to_xbox_buttons[1] = _gamepad_analog_button_black;
			preferences.game_control_to_xbox_buttons[2] = _gamepad_analog_button_x;
			preferences.game_control_to_xbox_buttons[3] = _gamepad_analog_button_y;
			preferences.game_control_to_xbox_buttons[4] = _gamepad_analog_button_b;
			preferences.game_control_to_xbox_buttons[5] = _gamepad_analog_button_white;
			preferences.game_control_to_xbox_buttons[6] = _gamepad_analog_button_a;
			preferences.game_control_to_xbox_buttons[7] = _gamepad_analog_button_right_trigger;
			preferences.game_control_to_xbox_buttons[8] = _gamepad_binary_button_start;
			preferences.game_control_to_xbox_buttons[9] = _gamepad_binary_button_back;
			preferences.game_control_to_xbox_buttons[10] = _gamepad_binary_button_left_thumb;
			preferences.game_control_to_xbox_buttons[11] = _gamepad_binary_button_right_thumb;
			break;

		case _button_preset_swap_b_and_left_trigger:
			preferences.game_control_to_xbox_buttons[0] = _gamepad_analog_button_a;
			preferences.game_control_to_xbox_buttons[1] = _gamepad_analog_button_black;
			preferences.game_control_to_xbox_buttons[2] = _gamepad_analog_button_x;
			preferences.game_control_to_xbox_buttons[3] = _gamepad_analog_button_y;
			preferences.game_control_to_xbox_buttons[4] = _gamepad_analog_button_left_trigger;
			preferences.game_control_to_xbox_buttons[5] = _gamepad_analog_button_white;
			preferences.game_control_to_xbox_buttons[6] = _gamepad_analog_button_b;
			preferences.game_control_to_xbox_buttons[7] = _gamepad_analog_button_right_trigger;
			preferences.game_control_to_xbox_buttons[8] = _gamepad_binary_button_start;
			preferences.game_control_to_xbox_buttons[9] = _gamepad_binary_button_back;
			preferences.game_control_to_xbox_buttons[10] = _gamepad_binary_button_left_thumb;
			preferences.game_control_to_xbox_buttons[11] = _gamepad_binary_button_right_thumb;
			break;

		case _button_preset_swap_b_and_right_thumb:
			preferences.game_control_to_xbox_buttons[0] = _gamepad_analog_button_a;
			preferences.game_control_to_xbox_buttons[1] = _gamepad_analog_button_black;
			preferences.game_control_to_xbox_buttons[2] = _gamepad_analog_button_x;
			preferences.game_control_to_xbox_buttons[3] = _gamepad_analog_button_y;
			preferences.game_control_to_xbox_buttons[4] = _gamepad_binary_button_right_thumb;
			preferences.game_control_to_xbox_buttons[5] = _gamepad_analog_button_white;
			preferences.game_control_to_xbox_buttons[6] = _gamepad_analog_button_left_trigger;
			preferences.game_control_to_xbox_buttons[7] = _gamepad_analog_button_right_trigger;
			preferences.game_control_to_xbox_buttons[8] = _gamepad_binary_button_start;
			preferences.game_control_to_xbox_buttons[9] = _gamepad_binary_button_back;
			preferences.game_control_to_xbox_buttons[10] = _gamepad_binary_button_left_thumb;
			preferences.game_control_to_xbox_buttons[11] = _gamepad_analog_button_b;
			break;

		/* port: the Master Chief Collection's Bumper Jumper for this game:
		jump on the left shoulder (the Duke's white) and melee on the right
		(its black), switching grenades on A, action and reload on B and the
		flashlight on X */
		case _button_preset_bumper_jumper:
			preferences.game_control_to_xbox_buttons[0] = _gamepad_analog_button_white;
			preferences.game_control_to_xbox_buttons[1] = _gamepad_analog_button_a;
			preferences.game_control_to_xbox_buttons[2] = _gamepad_analog_button_b;
			preferences.game_control_to_xbox_buttons[3] = _gamepad_analog_button_y;
			preferences.game_control_to_xbox_buttons[4] = _gamepad_analog_button_black;
			preferences.game_control_to_xbox_buttons[5] = _gamepad_analog_button_x;
			preferences.game_control_to_xbox_buttons[6] = _gamepad_analog_button_left_trigger;
			preferences.game_control_to_xbox_buttons[7] = _gamepad_analog_button_right_trigger;
			preferences.game_control_to_xbox_buttons[8] = _gamepad_binary_button_start;
			preferences.game_control_to_xbox_buttons[9] = _gamepad_binary_button_back;
			preferences.game_control_to_xbox_buttons[10] = _gamepad_binary_button_left_thumb;
			preferences.game_control_to_xbox_buttons[11] = _gamepad_binary_button_right_thumb;
			break;
	}

	preferences.invert_look = controls->invert_look;
	preferences.invert_look_aircraft_control = controls->flight_stick_aircraft_controls;
	controller_index = player_ui_globals.single_player_controller[local_player_index];
	if (controller_index != NONE)
	{
		input_abstraction_update_local_player_preferences(
			controller_index,
			&preferences);
	}
	else
	{
		input_abstraction_update_local_player_preferences(
			local_player_index,
			&preferences);
	}

	return;
}

void player_ui_set_active_player_profile(
	short local_player_index,
	long profile_index,
	struct player_profile *profile)
{
	match_assert(
		"c:\\halo\\SOURCE\\interface\\player_ui.c",
		0xE2,
		(local_player_index>=0) &&
		(local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS) &&
		(profile != NULL));

	player_ui_apply_pending_saved_game_file_deletions();
	player_ui_globals.local_players[local_player_index].active_profile_index = profile_index;
	csmemcpy(
		&player_ui_globals.local_players[local_player_index].profile,
		profile,
		sizeof(*profile));
	player_ui_remember_profile_path(local_player_index);
	/* port: and the input settings of that profile, or the defaults without one. Always read: a profile's index
	can be reused by another profile after a delete */
	{
		struct player_input_profile input;

		player_profile_get_input(profile_index, &input);
		player_input_profile_set_local_player(local_player_index, &input);
	}
	set_local_player_controls_from_player_profile(local_player_index);
	return;
}

/* port: saved game file deletion mailbox. Profile indices that the UI caches (each local player's active profile,
the last-used profile of player 1, the profile being edited) name a position in the mapfile, and the position changes
in two ways: the mapfile closes up over a deleted entry (saved_game_files.c remove_nth_entry_in_mapfile), and it is
rebuilt from the directory listing (enumerate_memory_units). Both post here, from any thread (a failed profile write
deletes on the write thread), and the game thread applies the posts in order, at its next tick (main.c) and before it
reads or sets a profile: player_ui_apply_pending_saved_game_file_deletions (the name predates the relisting and
failure posts) is the one place that follows the changes. Posts
come from one producer at a time (the mapfile mutex), except the flags. */
#define PLAYER_UI_DELETION_MAILBOX_SIZE 16
#define PLAYER_UI_PATH_SIZE 0x100
static long player_ui_deletion_mailbox[PLAYER_UI_DELETION_MAILBOX_SIZE];
static long player_ui_deletion_head;
static long player_ui_deletion_tail;
static volatile long player_ui_deletion_overflow;
static volatile long player_ui_relisted;
/* the directory path of each cached profile, which names it across a re-listing */
static char player_ui_active_profile_path[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS][PLAYER_UI_PATH_SIZE];
static char player_ui_edit_profile_path[PLAYER_UI_PATH_SIZE];
static short player_ui_edit_profile_type = NONE;

void player_ui_post_saved_game_file_deleted(
	long deleted_index)
{
	/* (single producer: the mapfile mutex; the index is stored plus one, zero marks an empty slot) */
	long slot = player_ui_deletion_head % PLAYER_UI_DELETION_MAILBOX_SIZE;

	if (__atomic_load_n(&player_ui_deletion_mailbox[slot], __ATOMIC_ACQUIRE) != 0)
	{
		/* full: the head stays, so the ring keeps its place once the game thread has drained */
		player_ui_deletion_overflow = 1;
	}
	else
	{
		__atomic_store_n(&player_ui_deletion_mailbox[slot], deleted_index + 1, __ATOMIC_RELEASE);
		player_ui_deletion_head++;
	}
	return;
}

/* the entries may have moved in a way nobody can describe (a compaction that failed partway): no cached profile is
trusted */
void player_ui_post_saved_game_files_unknown_change(
	void)
{
	player_ui_deletion_overflow = 1;
	return;
}

/* the saved games were listed again: the order need not be the old one */
void player_ui_post_saved_game_files_relisted(
	void)
{
	player_ui_relisted = 1;
	return;
}

static void player_ui_clear_edit_profile_cache(
	void)
{
	player_ui_edit_profile_path[0] = '\0';
	player_ui_edit_profile_type = NONE;
	return;
}

static void player_ui_remember_profile_path(
	short local_player_index)
{
	char *path = player_ui_active_profile_path[local_player_index];
	long profile_index = player_ui_globals.local_players[local_player_index].active_profile_index;

	path[0] = '\0';
	if (profile_index != NONE && !player_profile_get_enclosing_directory_path(profile_index, path))
		path[0] = '\0';
	return;
}

static void player_ui_set_edit_profile_index(
	long profile_index)
{
	player_ui_globals.edit_profile_index = profile_index;
	player_ui_clear_edit_profile_cache();
	if (profile_index != NONE)
	{
		player_ui_edit_profile_type = saved_game_file_get_type(profile_index);
		if (!saved_game_file_get_path_to_enclosing_directory(profile_index, player_ui_edit_profile_path))
			player_ui_edit_profile_path[0] = '\0';
	}
	return;
}

static void player_ui_clear_active_profile(
	short local_player_index)
{
	player_ui_globals.local_players[local_player_index].active_profile_index = NONE;
	player_ui_active_profile_path[local_player_index][0] = '\0';
	player_input_profile_set_local_player(local_player_index, NULL);
	return;
}

/* a cached index after one entry was deleted: NONE for the entry itself, one lower for each later entry of the same
memory unit */
static long player_ui_index_after_deletion(
	long index,
	long deleted_index)
{
	if (index == NONE)
		return NONE;
	if (index == deleted_index)
		return NONE;
	if (SAVED_GAME_FILE_INDEX_MEMORY_UNIT(index) == SAVED_GAME_FILE_INDEX_MEMORY_UNIT(deleted_index) &&
		SAVED_GAME_FILE_INDEX_FILE_INDEX(index) > SAVED_GAME_FILE_INDEX_FILE_INDEX(deleted_index))
		return index - (1L << SAVED_GAME_FILE_INDEX_FILE_INDEX_SHIFT);
	return index;
}

/* every cached profile index follows one deleted entry (a profile that was deleted has no index: a local player on
it plays with no profile and the default input settings, and keeps the record they have) */
static void player_ui_saved_game_file_deleted(
	long deleted_index)
{
	short local_player_index;

	for (local_player_index = 0; local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_player_index++)
	{
		long active = player_ui_globals.local_players[local_player_index].active_profile_index;
		long after = player_ui_index_after_deletion(active, deleted_index);

		if (active != NONE && after == NONE)
			player_ui_clear_active_profile(local_player_index);
		else
			player_ui_globals.local_players[local_player_index].active_profile_index = after;
	}
	player1_last_used_profile_index = player_ui_index_after_deletion(player1_last_used_profile_index, deleted_index);
	if (player_ui_globals.edit_profile_index != NONE)
	{
		player_ui_globals.edit_profile_index = player_ui_index_after_deletion(player_ui_globals.edit_profile_index, deleted_index);
		if (player_ui_globals.edit_profile_index == NONE)
		{
			player_ui_clear_edit_profile_cache();
		}
	}
	return;
}

/* no cached index can be trusted */
static void player_ui_forget_cached_profile_indices(
	void)
{
	short local_player_index;

	for (local_player_index = 0; local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_player_index++)
		player_ui_clear_active_profile(local_player_index);
	player1_last_used_profile_index = NONE;
	player_ui_globals.edit_profile_index = NONE;
	player_ui_clear_edit_profile_cache();
	return;
}

/* the saved games were listed again: every cached index is found again by the path of its profile, and one that is
not found is dropped. (player 1's last-used index is found again by its path when it is next read.) */
static void player_ui_find_cached_profiles_by_path(
	void)
{
	short local_player_index;

	for (local_player_index = 0; local_player_index < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local_player_index++)
	{
		if (player_ui_globals.local_players[local_player_index].active_profile_index != NONE)
		{
			long found = player_ui_active_profile_path[local_player_index][0] ?
				saved_game_file_find_profile_index_for_directory_path(
					player_ui_active_profile_path[local_player_index], _saved_game_file_type_player_profile) : NONE;

			if (found == NONE)
			{
				player_ui_clear_active_profile(local_player_index);
			}
			else
			{
				struct player_input_profile input;

				player_ui_globals.local_players[local_player_index].active_profile_index = found;
				player_profile_get_input(found, &input);
				player_input_profile_set_local_player(local_player_index, &input);
			}
		}
	}
	player1_last_used_profile_index = NONE;
	if (player_ui_globals.edit_profile_index != NONE)
	{
		player_ui_globals.edit_profile_index = player_ui_edit_profile_path[0] ?
			saved_game_file_find_profile_index_for_directory_path(
				player_ui_edit_profile_path, player_ui_edit_profile_type) : NONE;
		if (player_ui_globals.edit_profile_index == NONE)
		{
			player_ui_clear_edit_profile_cache();
		}
	}
	return;
}

/* the game thread applies what was posted, in the order: deletions, then (if the saved games were listed again) the
paths decide. A mailbox that overflowed (more deletes between ticks than it holds) or a compaction that failed cannot
say which indices moved, so nothing is trusted. This is the one function that follows every change to the indices. */
void player_ui_apply_pending_saved_game_file_deletions(
	void)
{
	long entry;

	while ((entry = __atomic_load_n(&player_ui_deletion_mailbox[player_ui_deletion_tail % PLAYER_UI_DELETION_MAILBOX_SIZE], __ATOMIC_ACQUIRE)) != 0)
	{
		__atomic_store_n(&player_ui_deletion_mailbox[player_ui_deletion_tail % PLAYER_UI_DELETION_MAILBOX_SIZE], 0, __ATOMIC_RELEASE);
		player_ui_deletion_tail++;
		player_ui_saved_game_file_deleted(entry - 1);
	}
	if (player_ui_deletion_overflow)
	{
		player_ui_deletion_overflow = 0;
		player_ui_relisted = 0;
		player_ui_forget_cached_profile_indices();
	}
	else if (player_ui_relisted)
	{
		player_ui_relisted = 0;
		player_ui_find_cached_profiles_by_path();
	}
	return;
}
/* end of the deletion mailbox */

/* port: the record of the profile a local player already plays with, saved again with a level finished or a last level
played: the input settings are not read again, which would wait for that save to finish */
void player_ui_update_active_player_profile_record(
	short local_player_index,
	long profile_index,
	struct player_profile *profile)
{
	match_assert(
		"c:\\halo\\SOURCE\\interface\\player_ui.c",
		0xE2,
		(local_player_index>=0) &&
		(local_player_index<MAXIMUM_NUMBER_OF_LOCAL_PLAYERS) &&
		(profile != NULL));

	player_ui_apply_pending_saved_game_file_deletions();
	csmemcpy(
		&player_ui_globals.local_players[local_player_index].profile,
		profile,
		sizeof(*profile));
	set_local_player_controls_from_player_profile(local_player_index);
	return;
}

void player0_look_invert_pitch(
	boolean invert)
{
	long string_list_index;
	wchar_t const *message;

	player_ui_globals.local_players[0].profile.controller_settings.invert_look = invert;
	platform_log("player0_look_invert_pitch: invert_look set to %d", (int)invert);
	if (player_ui_globals.local_players[0].active_profile_index != NONE)
	{
		string_list_index = tag_loaded(
			UNICODE_STRING_LIST_TAG,
			"ui\\shell\\strings\\temp_strings");
		if (string_list_index != NONE)
			message = unicode_string_list_get_string(string_list_index, 1);
		else
			message = L"";
		hud_message_to_all(message);
		player_profile_save(
			player_ui_globals.local_players[0].active_profile_index,
			&player_ui_globals.local_players[0].profile);
	}

	set_local_player_controls_from_player_profile(0);
	return;
}

static void clear_profile_edit_data(
	void)
{
	player_ui_globals.edit_profile_index = NONE;
	return;
}
