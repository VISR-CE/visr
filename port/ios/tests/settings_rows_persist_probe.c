/* Every settings row of every Xbox menu screen, stepped once through the production load, change and save path
(menu_functions.c's setting_load, setting_apply_now or setting_save, setting_text and setting_write, and the real
player_input_profile.c), with config.toml, the profile file and the host replaced by stores this probe reads back
as the next launch would. tools/test_settings_rows_persist.py fills in the rows and the menu code. */
#include "player_input_profile.h" /* (port/linux/game: the test builds player_input_profile.c with the probe) */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#define HALO_IOS 1
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(a) (sizeof(a) / sizeof((a)[0]))
#define MAXIMUM_STRINGS 64
#define _stricmp strcasecmp
typedef char boolean;
typedef unsigned char byte;
struct widget_instance
{
	struct widget_instance *parent;
	char const *name;
	long definition_tag_index;
	struct { struct { short selected_index, number_of_items; } list; } parameters;
};
struct pc_menu_setting
{
	long definition_index;
	char const *setting;
	long value_count;
	char const *values[MAXIMUM_STRINGS];
	short loaded_index;
};
struct player_profile_controller_settings
{
	byte look_sensitivity;
	boolean invert_look, flight_stick_aircraft_controls, autocenter;
	byte button_preset, joystick_preset;
	boolean vibration_disabled, ingame_help_disabled;
};
struct player_profile { int name; struct player_profile_controller_settings controller_settings; };

/* config.toml: every key port_config.c's table has, with its default (CONFIG_KEYS) */
struct config_key { char const *name, *default_text; char value[300]; int written; };
static struct config_key config_keys[] = {
/* CONFIG_KEYS */
};
static struct config_key *config_key(char const *name)
{
	size_t index;

	for (index = 0; index < NUMBEROF(config_keys); index++)
		if (!strcmp(config_keys[index].name, name))
			return &config_keys[index];
	return NULL;
}
/* fake: config.toml is the probe's store, read back as the next launch reads it */
int config_text(const char *name, char *text, size_t size)
{
	struct config_key *key = config_key(name);

	if (!key)
		return FALSE;
	snprintf(text, size, "%s", key->written ? key->value : key->default_text);
	return TRUE;
}
/* fake: the defaults are port_config.c's own */
int config_default(const char *name, char *text, size_t size)
{
	struct config_key *key = config_key(name);

	if (!key)
		return FALSE;
	snprintf(text, size, "%s", key->default_text);
	return TRUE;
}
/* fake: a write lands in the store */
int config_write(const char *name, const char *value)
{
	struct config_key *key = config_key(name);

	if (!key)
		return FALSE;
	snprintf(key->value, sizeof(key->value), "%s", value);
	key->written = TRUE;
	return TRUE;
}
int config_boolean(const char *name); /* (port_stubs.c's: false) */
static char last_log[400];
/* fake: the last line logged, for the refusals this probe expects */
void platform_log(const char *format, ...)
{
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(last_log, sizeof(last_log), format, arguments);
	va_end(arguments);
}

/* the host */
static int cloud, internet_running = TRUE;
static int host_sdl_cloud_saves_enabled(void) { return cloud; }
static void host_sdl_cloud_saves_set_enabled(int enabled) { cloud = enabled; }
static int p2p_running(void) { return internet_running; }
static void platform_internet_play_request(void) { }
static void xnet_start_internet_play(void) { }
static void platform_display_apply(void) { }

/* the profile file and player_ui's edit session (player_ui.c: saving ends the session) */
static struct player_profile disk_profile, edit_profile;
static struct player_input_profile disk_input, edit_input;
static long edit_index = NONE;
static struct player_profile *player_ui_get_edit_player_profile(void) { return edit_index == NONE ? NULL : &edit_profile; }
static long player_ui_get_edit_profile_index(void) { return edit_index; }
static struct player_input_profile *player_ui_get_edit_player_input(void) { return edit_index == NONE ? NULL : &edit_input; }
static boolean player_ui_edit_profile_is_dirty(void)
{
	return memcmp(&disk_profile, &edit_profile, sizeof(edit_profile)) || memcmp(&disk_input, &edit_input, sizeof(edit_input));
}
static boolean player_ui_save_profile(void)
{
	disk_profile = edit_profile;
	disk_input = edit_input;
	edit_index = NONE;
	return TRUE;
}
static void player_ui_begin_editing_profile(long index) { edit_index = index; edit_profile = disk_profile; edit_input = disk_input; }

/* menu_tags.c's: the row being stepped */
static struct pc_menu_setting *current_setting;
static struct pc_menu_setting *pc_menu_setting_get(long definition_index) { return current_setting; }

/* MENU */

struct row { char const *screen, *widget; int saves_on_close; struct pc_menu_setting setting; };
static struct row rows[] = {
/* ROWS */
};

static void launch_fresh(void)
{
	size_t index;

	for (index = 0; index < NUMBEROF(config_keys); index++)
		config_keys[index].written = FALSE;
	memset(&disk_profile, 0, sizeof(disk_profile));
	disk_profile.controller_settings.look_sensitivity = 3;
	player_input_profile_defaults(&disk_input);
	cloud = FALSE;
	edit_index = NONE;
}

int main(void)
{
	size_t index;
	int failures = 0, profile_rows = 0;

	for (index = 0; index < NUMBEROF(rows); index++)
	{
		struct row *row = &rows[index];
		struct pc_menu_setting *setting = &row->setting;
		struct widget_instance screen = { NULL, row->screen, 1, { { 0, 0 } } };
		struct widget_instance spinner = { &screen, row->widget, 2, { { 0, 0 } } };
		char text[300];
		short wanted;
		boolean saved;

		launch_fresh();
		player_ui_begin_editing_profile(0);
		current_setting = setting;
		setting->loaded_index = NONE;
		spinner.parameters.list.number_of_items = (short)setting->value_count;
		if (!setting_load(&spinner) || setting->loaded_index == NONE)
		{
			printf("FAIL %s (%s): the row does not read its value\n", row->widget, setting->setting);
			failures++;
			continue;
		}
		wanted = (short)((setting->loaded_index + 1) % setting->value_count);
		spinner.parameters.list.selected_index = wanted;
		saved = row->saves_on_close ? setting_save(&spinner) : setting_apply_now(&spinner, setting);
		if (!saved)
		{
			printf("FAIL %s (%s): the change to %s was refused (%s)\n", row->widget, setting->setting,
				setting->values[wanted], last_log);
			failures++;
			continue;
		}
		/* the next launch: what the stores hold, nothing of this session's */
		edit_index = NONE;
		memset(&edit_profile, 0, sizeof(edit_profile));
		memset(&edit_input, 0, sizeof(edit_input));
		player_ui_begin_editing_profile(0);
		if (!setting_text(setting->setting, text, sizeof(text), FALSE) || setting_value_index(setting, text) != wanted)
		{
			printf("FAIL %s (%s): changed to %s, read back as %s\n", row->widget, setting->setting,
				setting->values[wanted], text);
			failures++;
			continue;
		}

		/* a profile row with no profile being edited: refused and logged, never shown as saved */
		if (!strncmp(setting->setting, "profile.", 8))
		{
			profile_rows++;
			short shown;

			edit_index = NONE;
			last_log[0] = 0;
			if (setting_load(&spinner) || !strstr(last_log, setting->setting))
			{
				printf("FAIL %s (%s): with no profile, the row's read failure is not logged\n", row->widget,
					setting->setting);
				failures++;
				continue;
			}
			shown = spinner.parameters.list.selected_index;
			spinner.parameters.list.selected_index = (short)((shown + 1) % setting->value_count);
			last_log[0] = 0;
			if (setting_apply_now(&spinner, setting) || !strstr(last_log, setting->setting))
			{
				printf("FAIL %s (%s): with no profile, a change is dropped without a refusal\n", row->widget,
					setting->setting);
				failures++;
				continue;
			}
			if (spinner.parameters.list.selected_index != shown)
			{
				printf("FAIL %s (%s): with no profile, the refused change still shows\n", row->widget,
					setting->setting);
				failures++;
				continue;
			}
		}
	}
	/* iCloud saves are on by default: DEFAULTS shows on even while the player has them off */
	{
	char text[64] = "";

	cloud = FALSE;
	if (!setting_text("host.cloud_saves", text, sizeof(text), TRUE) || strcmp(text, "true"))
	{
		printf("FAIL host.cloud_saves: the default reads %s, not on\n", text);
		failures++;
	}
	if (!setting_text("host.cloud_saves", text, sizeof(text), FALSE) || strcmp(text, "false"))
	{
		printf("FAIL host.cloud_saves: turned off, it reads %s\n", text);
		failures++;
	}
	}
	printf("%d rows, %d of them the profile's: %d failed\n", (int)NUMBEROF(rows), profile_rows, failures);
	return failures ? 1 : 0;
}
