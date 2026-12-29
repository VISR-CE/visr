/*
PROFILE_SAVE_RECORD.C (test)

The real save of an edited player profile (source/interface/player_ui.c
player_ui_save_profile, player_ui_update_active_player_profile_record) and
the real write of a level reached (source/saved games/player_profile.c
player_profile_save_last_level_played, player_profile_save_level_completed),
against a fake disk of profile records. A setting saved from the menus must reach the record of each local
player on that profile, so that the next write of that record (a level
reached or finished) keeps it, and a level reached or finished while the
profile is open in the menus must survive that save. test_profile_save_record.py takes the code
(under_test.inc).
*/

#include "harness.h"

#include <wchar.h>

typedef unsigned short word;

#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define NUMBER_OF_SINGLE_PLAYER_LEVELS 10
#define NUMBER_OF_GAME_DIFFICULTY_LEVELS 4
#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define match_vassert(file, line, condition, ...) ((void)0)
#define error(level, ...) ((void)0)
#define ustrncmp wcsncmp
#define csmemcpy memcpy

enum { _saved_game_file_index_read_only_bit = 30 };
enum { _saved_game_file_type_player_profile = 1, _saved_game_file_type_game_variant = 2 };
enum { _variant_is_system_default_bit = 0 };

struct player_profile
{
	wchar_t player_name[12];
	struct { byte look_sensitivity, invert_look, vibration_disabled; } controller_settings;
	byte single_player_map_flags[NUMBER_OF_SINGLE_PLAYER_LEVELS];
	short last_single_player_map_played;
	word flags;
};
struct game_variant { wchar_t human_readable_game_description[24]; word flags; };
struct game_variant_options { int unused; };
struct player_input_profile { int mouse_sensitivity; };

#define PROFILE_COUNT 3
/* the fake disk: each profile's record and input settings, by index */
static struct player_profile disk[PROFILE_COUNT];
static struct player_input_profile disk_input[PROFILE_COUNT];
static int record_writes;

static struct
{
	long edit_profile_index;
	struct { union { struct player_profile player; struct game_variant variant; } original, current; } edit_profile;
	struct
	{
		long active_profile_index;
		struct player_profile profile;
	} local_players[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
} player_ui_globals;
static struct { struct player_input_profile original, current; } player_ui_edit_input;
static struct { struct game_variant_options original, current; } player_ui_edit_options;
static struct player_input_profile local_input[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
static int controls_set[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
static short current_level = 0;
static short current_difficulty = 0;

static long saved_game_file_get_type(long index) { return index >= 0 && index < PROFILE_COUNT ? _saved_game_file_type_player_profile : 0; }
static boolean player_ui_edit_profile_is_dirty(void) { return TRUE; }
static void player_ui_apply_pending_saved_game_file_deletions(void) {}
static void clear_profile_edit_data(void) { player_ui_globals.edit_profile_index = NONE; }
static void player_ui_set_edit_profile_index(long index) { player_ui_globals.edit_profile_index = index; }
static void player_input_profile_set_local_player(short local, struct player_input_profile const *input) { local_input[local] = *input; }
static void set_local_player_controls_from_player_profile(short local) { controls_set[local]++; }
static long playlist_profile_new(int unused, wchar_t const *name) { (void)unused; (void)name; return NONE; }
static void playlist_profile_save_with_options(long index, struct game_variant const *variant, struct game_variant_options const *options)
{ (void)index; (void)variant; (void)options; }
static boolean saved_game_file_get_path_to_enclosing_directory(long index, char *path) { (void)index; (void)path; return FALSE; }
static void saved_game_file_remember_last_used_multiplayer_variant_directory(char const *path) { (void)path; }
static void player_profile_save_with_input(long index, struct player_profile const *profile, struct player_input_profile const *input)
{
	disk[index] = *profile;
	disk_input[index] = *input;
	record_writes++;
}
static void player_profile_save(long index, struct player_profile const *profile) { disk[index] = *profile; record_writes++; }
static void player_profile_write(long index, struct player_profile const *profile, struct player_input_profile const *input)
{ (void)input; disk[index] = *profile; record_writes++; }
static short main_get_current_solo_level(void) { return current_level; }
static boolean saved_game_run_is_the_players(void) { return TRUE; }
static short game_difficulty_level_get(void) { return current_difficulty; }
static long player_ui_get_active_player_profile_index(short local) { return player_ui_globals.local_players[local].active_profile_index; }
static void player_ui_get_active_player_profile(short local, void *profile)
{ memcpy(profile, &player_ui_globals.local_players[local].profile, sizeof(struct player_profile)); }

void player_ui_update_active_player_profile_record(short local_player_index, long profile_index, struct player_profile *profile);

#include "under_test.inc"

/* player 1 plays with profile 1 (as the menus' campaign_profile activates it), and profile 1 is edited */
static void activate_and_edit(short local, long index)
{
	player_ui_globals.local_players[local].active_profile_index = index;
	player_ui_globals.local_players[local].profile = disk[index];
	player_ui_globals.edit_profile_index = index;
	player_ui_globals.edit_profile.original.player = disk[index];
	player_ui_globals.edit_profile.current.player = disk[index];
	player_ui_edit_input.original = player_ui_edit_input.current = disk_input[index];
}

static void setup(void)
{
	int index, local;

	memset(&player_ui_globals, 0, sizeof(player_ui_globals));
	for (local = 0; local < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; local++)
		player_ui_globals.local_players[local].active_profile_index = NONE;
	for (index = 0; index < PROFILE_COUNT; index++)
	{
		memset(&disk[index], 0, sizeof(disk[index]));
		disk[index].controller_settings.look_sensitivity = 3;
		disk[index].last_single_player_map_played = 0;
	}
}

int main(int argc, char **argv)
{
	char const *name = argc > 1 ? argv[1] : "";

	setup();
	if (!strcmp(name, "record-follows-save"))
	{
		/* a menu change saved: player 1's record has it, and its controls are set from it */
		activate_and_edit(0, 1);
		player_ui_globals.edit_profile.current.player.controller_settings.look_sensitivity = 7;
		player_ui_edit_input.current.mouse_sensitivity = 250;
		CHECK(player_ui_save_profile(), "the save failed");
		CHECK(disk[1].controller_settings.look_sensitivity == 7, "the file has %d", disk[1].controller_settings.look_sensitivity);
		CHECK(player_ui_globals.local_players[0].profile.controller_settings.look_sensitivity == 7,
			"player 1 still plays with sensitivity %d", player_ui_globals.local_players[0].profile.controller_settings.look_sensitivity);
		CHECK(controls_set[0] == 1, "player 1's controls were set %d times", controls_set[0]);
		CHECK(local_input[0].mouse_sensitivity == 250, "player 1's input settings are not the saved ones");
		return 0;
	}
	if (!strcmp(name, "level-keeps-saved-settings"))
	{
		/* a menu change saved, then the next level reached: the file keeps the change */
		activate_and_edit(0, 1);
		player_ui_globals.edit_profile.current.player.controller_settings.invert_look = TRUE;
		player_ui_globals.edit_profile.current.player.controller_settings.look_sensitivity = 9;
		CHECK(player_ui_save_profile(), "the save failed");
		current_level = 2;
		player_profile_save_last_level_played(0);
		CHECK(disk[1].last_single_player_map_played == 2, "the level was not written");
		CHECK(disk[1].controller_settings.invert_look && disk[1].controller_settings.look_sensitivity == 9,
			"the level's write put the old controller settings back (invert %d, sensitivity %d)",
			disk[1].controller_settings.invert_look, disk[1].controller_settings.look_sensitivity);
		return 0;
	}
	if (!strcmp(name, "other-players-untouched"))
	{
		/* player 2 on another profile keeps its own record */
		activate_and_edit(1, 2);
		player_ui_globals.local_players[1].profile.controller_settings.look_sensitivity = 5;
		activate_and_edit(0, 1);
		player_ui_globals.edit_profile.current.player.controller_settings.look_sensitivity = 8;
		CHECK(player_ui_save_profile(), "the save failed");
		CHECK(player_ui_globals.local_players[1].profile.controller_settings.look_sensitivity == 5,
			"player 2's record changed to %d", player_ui_globals.local_players[1].profile.controller_settings.look_sensitivity);
		CHECK(controls_set[1] == 0, "player 2's controls were set");
		return 0;
	}
	if (!strcmp(name, "progress-during-settings"))
	{
		/* the menus open on profile 1 while an unpaused game runs on; it reaches level 3, finishes level 2 on
		heroic, then the profile is saved with a changed setting: the file keeps the setting and the progress */
		activate_and_edit(0, 1);
		disk[1].single_player_map_flags[0] = FLAG(1);
		player_ui_globals.local_players[0].profile.single_player_map_flags[0] = FLAG(1);
		player_ui_globals.edit_profile.original.player.single_player_map_flags[0] = FLAG(1);
		player_ui_globals.edit_profile.current.player.single_player_map_flags[0] = FLAG(1);
		current_level = 3;
		player_profile_save_last_level_played(0);
		current_level = 2;
		current_difficulty = 3;
		player_profile_save_level_completed(0);
		player_ui_globals.edit_profile.current.player.controller_settings.look_sensitivity = 6;
		CHECK(player_ui_save_profile(), "the save failed");
		CHECK(disk[1].controller_settings.look_sensitivity == 6, "the setting was not saved (%d)",
			disk[1].controller_settings.look_sensitivity);
		CHECK(disk[1].last_single_player_map_played == 3, "the level reached was lost (the file has %d)",
			disk[1].last_single_player_map_played);
		CHECK(disk[1].single_player_map_flags[2] == FLAG(3), "the level finished was lost (flags %#x)",
			disk[1].single_player_map_flags[2]);
		CHECK(disk[1].single_player_map_flags[0] == FLAG(1), "earlier progress changed (flags %#x)",
			disk[1].single_player_map_flags[0]);
		CHECK(player_ui_globals.local_players[0].profile.last_single_player_map_played == 3 &&
			player_ui_globals.local_players[0].profile.single_player_map_flags[2] == FLAG(3),
			"player 1's record lost the progress");
		return 0;
	}
	if (!strcmp(name, "progress-of-other-profile-untouched"))
	{
		/* player 2 plays profile 2 and reaches a level while profile 1 is edited: profile 1's file gets none of it */
		activate_and_edit(1, 2);
		activate_and_edit(0, 1);
		player_ui_globals.local_players[0].active_profile_index = NONE;
		current_level = 4;
		player_profile_save_last_level_played(1);
		current_difficulty = 2;
		player_profile_save_level_completed(1);
		CHECK(player_ui_save_profile(), "the save failed");
		CHECK(disk[1].last_single_player_map_played == 0, "profile 1 took player 2's level (%d)",
			disk[1].last_single_player_map_played);
		CHECK(disk[1].single_player_map_flags[4] == 0, "profile 1 took player 2's finished level");
		CHECK(disk[2].last_single_player_map_played == 4 && disk[2].single_player_map_flags[4] == FLAG(2),
			"profile 2 lost its progress");
		return 0;
	}
	fprintf(stderr, "no case %s\n", name);
	return 2;
}
