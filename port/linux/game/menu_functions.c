/*
MENU_FUNCTIONS.C

The event handler functions the menus written in XML can run besides the
game's (menu_tags.c names them; ui_widget_event_handler_function_invoke
calls them from PC_MENU_FUNCTION_BASE on):

- "port quit game" (and the PC version's "main menu quit game") quits, as
  closing the window does;
- the PC version's "profile set edit begin" begins editing the first player
  profile, as its settings screens need, and fails with none: the main
  menu's then asks for a new one's name, as the menu's other items do, and
  its handlers open the screens that make the profile ("new campaign
  decision", after which Settings' is the one being edited);
- "gamespy screen init" hides the server browser's error and filter panels,
  and the title of the mode "mp type set mode" did not choose (Internet or
  LAN);
- its buttons' events: "mouse emit back event" and "mouse emit x event" push
  B and X (as the mouse does), "emit custom activation event" (an OK
  button) runs the screen's custom activation handler, "single prev cl item
  activated" (an item chosen) its list's, and its back handlers go back;
- "port setting load", on a spinner's created event, shows the value its
  setting has (or the nearest of its values): config.toml's, or for
  "profile.<field>" the controller's in the profile being edited;
- "port setting save", on its deleted event, writes the value shown back,
  if the player changed it;
- the settings screens' (tools/port_settings.py): "port settings help"
  shows the help of the row chosen (and Video Setup's
  Resolution or Window Size, for the display mode shown), and the About
  screen's "port about version" and "port about build" (and its SEND LOG row's "port send log" and "port send log status");
- Xbox settings (tools/xbox_menus.py) run "port setting changed" after each
  direction press and "port settings defaults apply" on X. Video applies
  its window on "port settings close"; controller changes save the profile.
- Controls Setup's: the keyboard and mouse's controls, two bindings each,
  shown a group at a time ("controls update menu"); "controls begin
  binding" takes the next key or button pressed for the binding left and
  right choose ("controls binding slot"). The screen ("port controls
  init") saves each capture or clear; "port controls defaults" resets and
  saves.

A spinner's values are its strings' (setting= and values= in its <widget>,
menu_tags.c's pc_menu_setting).

The rest are the PC version's, which its menus (the sources in tools/menu_sources)
name and the Xbox's has not: they do nothing yet, and succeed, so that what
their handlers open opens.
*/

#include "cseries.h"
#include "cseries_windows.h"
#include "../../runtime/include/host_log_private.h"
#include "input/input.h"
#include "interface/event_manager.h"
#include "interface/player_ui.h"
#include "interface/ui_widget.h"
#include "interface/ui_widget_event_handler_functions.h"
#include "interface/virtual_keyboard.h"
#include "main/main.h"
#include "test_focus_walk.h"
#include "networking/network_game_manager.h"
#include "saved games/player_profile.h"
#include "saved games/saved_game_files.h"
#include "tag_files/tag_files.h"
#include "tag_files/tag_groups.h"
#include "text/text_group.h"
#include "text/unicode.h"

#include "player_input_profile.h"
#include "halo_menus.h"
#include "halo_player_text.h"
#include "halo_ui_surface.h"
#include "halo_menu_meta.h"
#include "../../runtime/include/halo_text_field.h"
#include "../../runtime/include/halo_ui_grid.h"
#include "../../runtime/include/halo_ui_chip_row.h"
#include "../../runtime/include/halo_ui_map_tabs.h"
#include "../../runtime/include/halo_ui_map_art.h"
#include "../../runtime/include/halo_ui_drag.h"
#include "../include/halo_ui_pointer.h"
#include "menu_edit_begin.h"
#include "../../runtime/include/halo_ui_chip_row.h"
#include "halo_network_version.h"
#include "halo_network_join.h"
#include "halo_network_content.h"
#include "custom_edition_cache.h"
#include "custom_edition_maps.h"
#include "../../runtime/stock_maps.h"
#include "text_filter.h"
/* (internet play's server browser: the platform layer's) */
#include "../src/p2p.h"
#include "../src/port_config.h"
#include "../src/port_graphics_modes.h"
#include "../src/halo_host_flags.h"
#include "../src/halo_internet.h"
#include "../src/halo_direct_ip.h"
#include "../include/menu_gametype.h"
#include "../include/menu_live_rows.h"
#include "../include/halo_development_hooks.h"
#include "../src/halo_direct_link.h"
#ifdef HALO_IOS
#include "../src/halo_lan_targets.h"
#include "../src/posix.h"
/* These host imports are declared here because game sources do not include
   the guest runtime headers (guest/runtime/guest_host.h). */
int host_sdl_cloud_saves_enabled(void);
void host_sdl_cloud_saves_set_enabled(int enabled);
void host_sdl_cloud_saves_status(char *buffer, unsigned int size);
void host_sdl_app_version(char *buffer, unsigned int size);
void host_sdl_app_build(char *buffer, unsigned int size);
void host_sdl_send_log_start(void);
void host_sdl_open_website(int page);
int host_sdl_is_phone(void);
int host_gamepad_physical_count(void);
void host_sdl_send_log_status(char *buffer, unsigned int size);
#endif

#include <ctype.h>
#include <stdlib.h>
#include <string.h>

/* (string.h hides it from ISO C, as the game is compiled) */
char *strtok_r(char *string, char const *delimiters, char **rest);
#include <xtl.h>
#include "menu_geometry.h"
#include "menu_filters.h"
#include "ui_widget_kept.h"

/* the platform layer's (port/linux/src) */
void platform_log(char const *format, ...);
void platform_show_message(char const *title, char const *message);
#ifdef HALO_IOS
/* (sdl_platform.c) ask the player, at the next pump, whether to turn
internet play on */
void platform_internet_play_request(void);
int menu_in_network_game(void);
/* (platform.h) presented frames, and the debug.menu_ready_shot frame (d3d8_device.c) */
unsigned long platform_clock_frames(void);
void platform_ready_screenshot_request(void);
void platform_ready_screenshot_request_named(char const *name);
int platform_ready_screenshot_taken(void);
#endif
void platform_request_quit(void);
char const *pc_menu_function_name(long function_index);
char const *pc_menu_game_data_input_name(long function_index);
void event_manager_post_button(short controller_index, short button_index);
int config_text(char const *name, char *text, unsigned int size);
int config_write(char const *name, char const *value);
int config_boolean(char const *name);
long config_integer(char const *name);
int config_default(char const *name, char *text, unsigned int size);
char const *config_string(char const *name);
/* the graphics mode in force (enum graphics_mode, port_graphics_modes.h) and its name; the mode's name while it
replaces a setting's own value, else NULL (port_config.h) */
int config_profile_sets(char const *name);
int config_graphics_mode(void);
char const *config_graphics_mode_name(void);
char const *config_graphics_replaces(char const *name);
void platform_display_apply(void);
void platform_binding_capture_begin(void);
int platform_binding_capture_poll(int *input);
void halo_input_name(int input, char *name, unsigned int size);
int halo_input_from_name(const char *name);
unsigned short halo_input_stable_code(int input);
int halo_input_from_stable(unsigned short code);
short pc_menu_string_index(long definition_index);
wchar_t const *pc_menu_widget_text(long definition_index);

/* the game's (port) */
boolean ui_widget_port_dispatch_event(struct widget_instance *widget, short event_type, short controller_index,
	boolean *deleted);
void ui_widget_port_go_back(struct widget_instance *widget);
short ui_widget_port_list_index(struct widget_instance *list_widget);
short ui_widget_port_pointer_x(void);
/* which of its captions the screen's bar action on the button shows (its strings=) */
void ui_widget_port_bar_caption(struct widget_instance *screen, short button, short index);
void ui_widget_port_bar_dim(struct widget_instance *screen, short button, boolean dim);
void ui_widget_port_bar_hide(struct widget_instance *screen, short button, boolean hide);
boolean ui_widget_port_saved_game(char const **map_name, short *level, short *difficulty);
char const *ui_widget_event_handler_function_name(long function_index);
short main_get_solo_level_from_name(char const *name);
boolean player_name_clean(wchar_t *name, long count);

boolean pc_menu_event_function_invoke(struct widget_instance *widget, struct event_record *event,
	long function_index, boolean *widget_deleted);
void pc_menu_game_data_function_invoke(struct widget_instance *widget, long function);

/* ---------- constants */

#define MAXIMUM_STRINGS 64
/* the PC version's custom activation event (this engine never sends it) */
#define EVENT_CUSTOM_ACTIVATION 32
/* event_manager.c keeps this event type private, as ui_widget.c does. */
#define EVENT_LEFT_STICK 1
#define BUTTON_A 0
#define BUTTON_B 1
#define BUTTON_X 2
#define BUTTON_START 12

enum
{
	_pc_menu_function_quit_game,
	_pc_menu_function_setting_load,
	_pc_menu_function_setting_save,
	NUMBER_OF_PC_MENU_FUNCTIONS
};

/* ---------- structures */

/* a widget, as ui_widget.c has it */
struct widget_instance
{
	long definition_tag_index;
	char const *name;
	short local_player_index;
	short horizontal_offset;
	short vertical_offset;
	short type;
	boolean visible;
	boolean render_regardless_of_controller_index;
	boolean disabled;
	boolean pause_game_time;
	boolean delete_recursion_lock;
	boolean widget_is_error_dialog;
	boolean close_if_local_player_controller_present;
	byte pad17;
	long creation_time;
	unsigned long milliseconds_to_auto_close;
	unsigned long auto_close_fade_time;
	real alpha_modifier;
	struct widget_instance *previous;
	struct widget_instance *next;
	struct widget_instance *parent;
	struct widget_instance *child;
	struct widget_instance *focused_child;
	union
	{
		struct
		{
			wchar_t *text;
			short string_list_index;
		} text_box;
		struct
		{
			short selected_index;
			short last_list_tab_direction;
			void *list_items;
			word number_of_items;
			struct widget_instance *extended_description;
			wchar_t *item_text;
		} list;
	} parameters;
	struct
	{
		short current_frame_index;
		short first_frame_index;
		short last_frame_index;
		short number_of_sprite_frames;
	} animation;
};

typedef char verify_widget_instance_size[
	sizeof(struct widget_instance) == 0x58 ? 1 : -1];
typedef char verify_widget_instance_child_offset[
	offsetof(struct widget_instance, child) == 0x34 ? 1 : -1];
typedef char verify_widget_instance_parent_offset[
	offsetof(struct widget_instance, parent) == 0x30 ? 1 : -1];
typedef char verify_widget_instance_selected_index_offset[
	offsetof(struct widget_instance, parameters.list.selected_index) == 0x3C ? 1 : -1];
typedef char verify_widget_instance_number_of_items_offset[
	offsetof(struct widget_instance, parameters.list.number_of_items) == 0x44 ? 1 : -1];
typedef char verify_widget_instance_animation_offset[
	offsetof(struct widget_instance, animation) == 0x50 ? 1 : -1];

/* menu_tags.c's */
struct pc_menu_setting
{
	long definition_index;
	char const *setting;
	long value_count;
	char const *values[MAXIMUM_STRINGS];
	short loaded_index;
};

struct pc_menu_setting *pc_menu_setting_get(long definition_index);
int pc_menu_display_rate_refresh(void);

/* ---------- private code */

static boolean campaign_profile(short controller, struct player_profile *profile);

static boolean text_is_number(char const *text, double *number)
{
	char *end;

	*number = strtod(text, &end);
	return *text && !*end;
}

/* whether the widget is one of a spinner's items, which the game makes of
its strings from its own definition, handlers and all (ui_widget.c,
ui_widget_load_children_recursive) */
static boolean spinner_item(struct widget_instance const *widget)
{
	return widget->parent && widget->parent->definition_tag_index == widget->definition_tag_index;
}

/* the value shown for the setting's: the same one, else the nearest number */
static short setting_value_index(struct pc_menu_setting const *setting, char const *current)
{
	double current_number, value_number, distance = 0.0;
	short index, nearest = 0;

	for (index = 0; index < setting->value_count; index++)
	{
		if (!_stricmp(setting->values[index], current))
			return index;
	}
	if (!text_is_number(current, &current_number))
		return 0;
	for (index = 0; index < setting->value_count; index++)
	{
		if (text_is_number(setting->values[index], &value_number))
		{
			double gap = value_number > current_number ? value_number - current_number : current_number - value_number;

			if (index == 0 || gap < distance)
			{
				distance = gap;
				nearest = index;
			}
		}
	}
	return nearest;
}

/* the profile's settings ("profile.<field>"): those of the controller in
the profile being edited */
static struct
{
	char const *name;
	short field;
	/* its default (player_profile.c's new profile's) */
	byte default_value;
} const profile_settings[] =
{
	{ "profile.look_sensitivity", 0, 3 },
	{ "profile.invert_look", 1, FALSE },
	{ "profile.flight_inversion", 2, FALSE },
	{ "profile.autocenter", 3, FALSE },
	{ "profile.button_preset", 4, 0 },
	{ "profile.joystick_preset", 5, 0 },
	{ "profile.vibration", 6, TRUE },
	{ "profile.ingame_help", 7, TRUE },
};

static byte *profile_setting_field(struct player_profile *profile, short field)
{
	struct player_profile_controller_settings *controls = &profile->controller_settings;

	switch (field)
	{
	case 0: return &controls->look_sensitivity;
	case 1: return (byte *)&controls->invert_look;
	case 2: return (byte *)&controls->flight_stick_aircraft_controls;
	case 3: return (byte *)&controls->autocenter;
	case 4: return &controls->button_preset;
	case 5: return &controls->joystick_preset;
	case 6: return (byte *)&controls->vibration_disabled;
	case 7: return (byte *)&controls->ingame_help_disabled;
	}
	return NULL;
}

static boolean profile_setting_boolean(short field)
{
	return field != 0 && field != 4 && field != 5;
}

/* a setting's value as text, or (default_value) its default: config.toml's,
or the profile's */
static boolean setting_text(char const *name, char *text, unsigned int size, boolean default_value)
{
	short index;

#ifdef HALO_IOS
	if (!strcmp(name, "host.cloud_saves"))
	{
		snprintf(text, size, "%s", default_value || host_sdl_cloud_saves_enabled() ? "true" : "false");
		return TRUE;
	}
#endif
	if (strncmp(name, "profile.", 8))
	{
		if (!(default_value ? config_default(name, text, size) : config_text(name, text, size)))
			return FALSE;
		/* (display.mode empty: display.fullscreen's, as the window has it:
		sdl_platform.c) */
		if (!strcmp(name, "display.mode") && !text[0])
			snprintf(text, size, "%s", default_value || config_boolean("display.fullscreen") ? "borderless" : "windowed");
		/* (display.window_size empty: 640x480 times display.window_scale, as
		older versions set it) */
		if (!strcmp(name, "display.window_size") && !text[0])
		{
			char scale_text[32] = "";
			long scale;

			if (default_value)
				config_default("display.window_scale", scale_text, sizeof(scale_text));
			else
				config_text("display.window_scale", scale_text, sizeof(scale_text));
			scale = atol(scale_text);
			if (scale < 1)
				scale = 1;
			snprintf(text, size, "%ldx%ld", 640 * scale, 480 * scale);
		}
		return TRUE;
	}
	for (index = 0; index < NUMBEROF(profile_settings); index++)
	{
		struct player_profile *profile = player_ui_get_edit_player_profile();
		short field = profile_settings[index].field;
		long value;

		if (strcmp(name, profile_settings[index].name))
			continue;
		if (default_value)
			value = profile_settings[index].default_value;
		else if (profile && profile_setting_field(profile, field))
			value = *profile_setting_field(profile, field);
		else
			return FALSE;
		/* (vibration and help are kept as their opposites) */
		if (!default_value && (field == 6 || field == 7))
			value = !value;
		if (profile_setting_boolean(field))
			snprintf(text, size, "%s", value ? "true" : "false");
		else
			snprintf(text, size, "%ld", value);
		return TRUE;
	}
	/* the profile's input settings (player_input_profile.c) */
	if (player_input_profile_is_setting(name))
	{
		struct player_input_profile *input = player_ui_get_edit_player_input();

		if (default_value)
			return player_input_profile_default_text(name, text, size);
		return input && player_input_profile_text(input, name, text, size);
	}
	return FALSE;
}

static boolean setting_write(char const *name, char const *value)
{
	short index;

#ifdef HALO_IOS
	if (!strcmp(name, "host.cloud_saves"))
	{
		host_sdl_cloud_saves_set_enabled(!strcmp(value, "true"));
		return TRUE;
	}
#endif
	if (strncmp(name, "profile.", 8))
		return config_write(name, value);
	for (index = 0; index < NUMBEROF(profile_settings); index++)
	{
		struct player_profile *profile = player_ui_get_edit_player_profile();
		short field = profile_settings[index].field;
		byte *place;
		long number;

		if (strcmp(name, profile_settings[index].name))
			continue;
		if (!profile || !(place = profile_setting_field(profile, field)))
			return FALSE;
		number = profile_setting_boolean(field) ? !strcmp(value, "true") : atol(value);
		if (field == 6 || field == 7)
			number = !number;
		*place = (byte)number;
		return TRUE;
	}
	if (player_input_profile_is_setting(name))
	{
		struct player_input_profile *input = player_ui_get_edit_player_input();

		return input && player_input_profile_set_text(input, name, value);
	}
	return FALSE;
}

static boolean setting_load(struct widget_instance *widget)
{
	struct pc_menu_setting *setting = pc_menu_setting_get(widget->definition_tag_index);
	char current[300];

	if (spinner_item(widget))
		return TRUE;
	if (!setting)
		return FALSE;
	if (!setting_text(setting->setting, current, sizeof(current), FALSE))
	{
		/* the row shows its first value, as the engine made it, and a change to it is refused, logged and put
		back (setting_apply_now) */
		setting->loaded_index = NONE;
		widget->parameters.list.selected_index = 0;
		platform_log("menus: could not read %s for its row", setting->setting);
		return FALSE;
	}
	setting->loaded_index = setting_value_index(setting, current);
	if (setting->loaded_index < (short)widget->parameters.list.number_of_items)
		widget->parameters.list.selected_index = setting->loaded_index;
	return TRUE;
}

static boolean setting_save(struct widget_instance *widget)
{
	struct pc_menu_setting *setting = pc_menu_setting_get(widget->definition_tag_index);

	if (spinner_item(widget))
		return TRUE;
	if (!setting || setting->loaded_index == NONE || widget->parameters.list.selected_index < 0 ||
		widget->parameters.list.selected_index >= setting->value_count)
		return FALSE;
	if (widget->parameters.list.selected_index == setting->loaded_index)
		return TRUE;
	if (!config_write(setting->setting, setting->values[widget->parameters.list.selected_index]))
	{
		platform_log("menus: could not write %s to config.toml", setting->setting);
		return FALSE;
	}
	platform_log("menus: %s = %s (from the next start)", setting->setting, setting->values[widget->parameters.list.selected_index]);
	setting->loaded_index = widget->parameters.list.selected_index;
	return TRUE;
}

static short controller_of(struct widget_instance const *widget)
{
	return widget->local_player_index >= 0 && widget->local_player_index < 4 ? widget->local_player_index : 0;
}

/* the controller the event came from, else the widget's */
static short event_controller(struct widget_instance const *widget, struct event_record const *event)
{
	return event && event->controller_index >= 0 && event->controller_index < 4 ?
		event->controller_index : controller_of(widget);
}

/* runs the custom activation handler of the widget's list, or the nearest
of its parents' that has one (widget_deleted: the widget went with its
screen) */
static boolean item_activated(struct widget_instance *widget, short controller, boolean *widget_deleted)
{
	struct widget_instance *parent;

	for (parent = widget->parent; parent; parent = parent->parent)
	{
		boolean deleted;

		if (ui_widget_port_dispatch_event(parent, EVENT_CUSTOM_ACTIVATION, controller, &deleted))
		{
			if (deleted)
				*widget_deleted = TRUE;
			return TRUE;
		}
	}
	return FALSE;
}

/* whether the multiplayer menu's choice was LAN, not Internet (mp type set
mode) */
static boolean lan_mode;

/* hides the descendants of the widget with the name */
/* ---------- focus
Every move of a widget's focus goes through these two (tools/test_focus_assignments.py refuses a `focused_child =` anywhere
else in this file, except clearing it): a focus set on a descendant alone leaves the screen's real focus (the chain an
event follows, parent to focused child) on another panel, and no handler on the descendant's list is ever reached. */

/* a parent's own focus on one of its children (and its selection, when it is a list). Does not touch the ancestors: for a
parent that already holds the focus, or a screen at the root. */
static void focus_child(struct widget_instance *parent, struct widget_instance *child)
{
	struct widget_instance *item;
	short index = 0;

	for (item = parent->child; item && item != child; item = item->next)
		index++;
	parent->focused_child = child;
	if (parent->type != 1 && parent->type != 2)   /* (a text box's parameters are not a list's, and a spinner's index is its value) */
		parent->parameters.list.selected_index = index;
}

/* the focus on a widget and on every ancestor, as a pointer click does: the chain the screen's events follow ends at it */
static void focus_chain(struct widget_instance *widget)
{
	for (; widget && widget->parent; widget = widget->parent)
		focus_child(widget->parent, widget);
}

static void hide_named(struct widget_instance *widget, char const *name)
{
	struct widget_instance *child;

	for (child = widget->child; child; child = child->next)
	{
		if (!strcmp(child->name, name))
			child->visible = FALSE;
		hide_named(child, name);
	}
}

/* the server browser's panels for errors and filters are hidden until they
are wanted, and its title is Internet's or LAN's (gamespy screen init) */
static void server_browser_initialize(struct widget_instance *screen)
{
	struct widget_instance *child;

	hide_named(screen, lan_mode ? "header_internet" : "header_lan");
	/* (a widget's name is its definition's: the last part of ours) */
	for (child = screen->child; child; child = child->next)
	{
		if (!strcmp(child->name, "gamespy_error_fullscreen") || !strcmp(child->name, "filters_screen"))
		{
			child->visible = FALSE;
			if (screen->focused_child == child)
				screen->focused_child = NULL;
		}
	}
	for (child = screen->child; child && !screen->focused_child; child = child->next)
	{
		if (child->visible && child->type == 3)
			focus_child(screen, child);
	}
}

/* the local player whose SETTINGS is open: the one whose screen ran "profile set edit begin" (a pause menu belongs to
the player who paused, ui_widget.c loads it for that player). Player 1 at the main menu and wherever nothing says. */
static short settings_player;

unsigned char pc_menu_split_players(void);

/* the profile the settings edit when it is not player 1's: in a game with several players on this device (split
screen, the two displays of a folding phone), the active profile of the player who opened SETTINGS. Several players
are counted as pc_menu_split_players counts them: player_spawn_count alone is 2 only in co-op here, and 1 in a
split-screen network game. NONE at the main menu, in a game of one player here, for player 1 and for a player with
no profile: those take player 1's, as the campaign has it. */
static long settings_player_profile(void)
{
	if (settings_player <= 0 || settings_player >= MAXIMUM_LOCAL_PLAYERS || main_menu_is_active() ||
		!pc_menu_split_players())
		return NONE;
	return player_ui_get_active_player_profile_index(settings_player);
}

/* begins editing a profile for the settings, the one way they get one: "profile set edit begin" (the main menu's and
the pause menu's SETTINGS), each settings screen as it opens (menu_tags.c's menu_settings_screen_opened: the main
menu's SETTINGS opens the hub in the profile picker's place, and BACK from the hub's PROFILES picker reopens it,
neither through "profile set edit begin"), a new profile's settings and the debug screens. With keep_picked, a
profile already being edited stays the one edited (the PROFILES picker's choice), read again from its file: the
copy is the whole profile, campaign progress too, and a copy kept while a level finished would write the older
progress back with the next change. A copy with changes not yet saved is kept as it is. Otherwise, and when the
kept profile's file cannot be read again, the opening player's profile begins (settings_player_profile), else
player 1's (as the campaign has it). FALSE when there is none. */
boolean pc_menu_profile_edit_begin(boolean keep_picked)
{
	struct player_profile profile;
	long index = player_ui_get_edit_profile_index();
	long players = settings_player_profile();
	short controller = player_ui_get_single_player_local_player_controller(0);

	/* (in a game of several players here, a profile kept is the opening player's own or none) */
	if (keep_picked && player_ui_get_edit_player_profile() && index != NONE && (players == NONE || players == index))
	{
		if (player_ui_edit_profile_is_dirty())
			return TRUE;
		player_ui_begin_editing_profile(index);
		if (player_ui_get_edit_player_profile())
			return TRUE;
		platform_log("menus: the profile being edited could not be read again; editing player 1's");
	}
	if (players != NONE)
	{
		player_ui_begin_editing_profile(players);
		if (player_ui_get_edit_profile_index() == players)
			return TRUE;
		platform_log("menus: the opening player's profile could not be read; editing player 1's");
	}
	/* (on the controller the one player here plays on: a campaign begun on the second keeps it, where controller 0
	here would take the game from it at the next checkpoint loaded) */
	if (!campaign_profile(controller == NONE ? 0 : controller, &profile))
		return FALSE;
	player_ui_begin_editing_profile(player_ui_get_active_player_profile_index(0));
	return TRUE;
}

/* the game's own function of the name (as its tags name it), run for the
widget: for ours of a name of the game's, which do more than it */
static boolean game_function(char const *name, struct widget_instance *widget, struct event_record *event,
	boolean *widget_deleted)
{
	char const *function;
	long index;

	for (index = 0; (function = ui_widget_event_handler_function_name(index)) != NULL; index++)
	{
		if (!strcmp(function, name))
			return ui_widget_event_handler_function_invoke(widget, event, (word)index, widget_deleted);
	}
	return FALSE;
}

/* "profile set edit begin": Settings, the main menu's and a game's pause
menu's. With no profile, the main menu's asks for a new one's name, as the
menu's other items do ("new game if no plyr profiles"), and fails: the
screens its handler then opens make the profile and edit it
(new_profile_decision). Without the name asked, they made none, and showed
"new campaign decision" as failed. The pause menu's has no such screens,
and only fails. */
static boolean profile_edit_begin(struct widget_instance *widget, struct event_record *event,
	boolean *widget_deleted)
{
	settings_player = widget ? controller_of(widget) : 0;
	if (pc_menu_profile_edit_begin(FALSE))
		return TRUE;
	/* (a press: the profile is made on its controller) */
	if (main_menu_is_active() && event && event->controller_index >= 0 && event->controller_index < 4)
		game_function("new campaign chosen", widget, event, widget_deleted);
	return FALSE;
}

/* "new campaign decision" (the screen after a new profile's name, each of
the main menu's items having its own): the game's makes the profile, if the
name was entered. Settings' then begins editing it: the PC version's screens
open Settings with nothing more run, and its screen closes at once with no
profile being edited ("close if not editing profile"). */
static boolean new_profile_decision(struct widget_instance *widget, struct event_record *event,
	boolean *widget_deleted)
{
	if (!game_function("new campaign decision", widget, event, widget_deleted))
		return FALSE;
	return strcmp(widget->name, "settings_creating_profile") || pc_menu_profile_edit_begin(FALSE);
}

/* ---------- the campaign */

/* the most rows a list of ours has */
#define MAXIMUM_ROWS 11
#define ROW_TEXT_LENGTH 64
#define MAXIMUM_PROFILES 32
#define SOUND_ERROR 4
#define SOUND_FORWARD 2
#define SOUND_BACK 3

/* (an index whose profile reads: saved_game_files.c's) */
#define PROFILE_VALID_BIT 0x80000000UL

/* the descendant of the widget with the name (a widget's name is its
definition's: the last part of ours), the nth of them */
static struct widget_instance *descendant(struct widget_instance *widget, char const *name, long *nth)
{
	struct widget_instance *child;

	for (child = widget->child; child; child = child->next)
	{
		struct widget_instance *found;

		if (!strcmp(child->name, name) && (*nth)-- == 0)
			return child;
		found = descendant(child, name, nth);
		if (found)
			return found;
	}
	return NULL;
}

static struct widget_instance *named(struct widget_instance *widget, char const *name, long nth)
{
	return widget ? descendant(widget, name, &nth) : NULL;
}

/* ---------- test input */

/* The text of the row the focus is on, as its widget draws it (a text box's text is the string it rendered last, search
and replace done): the first text box under the deepest focused widget that has one, ASCII, in `text`. 1 when there is
such a row, 0 when no screen is up or nothing in it has the focus. This is how debug.test_input's "focus:LABEL" walk
reads the menu (test_focus_walk.h), whatever the screen: no table of rows, no names of screens. */
static struct widget_instance *first_text_box(struct widget_instance *widget)
{
	struct widget_instance *child;

	for (child = widget->child; child; child = child->next)
	{
		struct widget_instance *found;

		if (child->type == 1 && child->visible && child->parameters.text_box.text && child->parameters.text_box.text[0])
			return child;
		found = first_text_box(child);
		if (found)
			return found;
	}
	return NULL;
}

/* (game thread only) */
boolean game_in_progress(void);   /* (the multiplayer engine alone, game_engine_running, is false in a campaign) */
boolean game_time_initialized(void);   /* (game_in_progress asserts on a game time that does not exist yet: the pad is polled before it does) */
extern boolean transport_initialized;
boolean transport_network_available(void);

/* the networking a scripted capture's screens need is up (test_focus_walk.h's test_network_ready) */
int menu_test_network_ready(void)
{
	static int gave_up_logged;
	int up = transport_initialized && transport_network_available();
	int ready = test_network_ready(up, platform_clock_frames());

	if (ready && !up && !gave_up_logged && *config_string("debug.test_input"))   /* a capture with no link says so instead of showing a networking error unexplained */
	{
		gave_up_logged = 1;
		platform_log("test input: networking is not up after %d frames (no link); opening screens anyway", TEST_NETWORK_WAIT_FRAMES);
	}
	return ready;
}

static int menu_test_screen_up(void) { return ui_widget_port_active_screen(0) != NULL; }
static int menu_test_game_time_exists(void) { return game_time_initialized(); }
static int menu_test_game_in_progress(void) { return game_in_progress(); }

/* a screen is up (or a game runs) and networking is ready: the scripted input's clock begins, and a sequence opens its next screen
(game thread only; test_focus_walk.h's test_script_ready) */
int menu_test_screen_ready(void)
{
	static struct test_ready_engine const engine = { menu_test_screen_up, menu_test_game_time_exists, menu_test_game_in_progress,
		menu_test_network_ready };

	return test_script_ready(&engine);
}

boolean main_port_main_menu_loaded(void);   /* (main.c) */
#ifdef HALO_IOS
int map_pictures_render_active(void);       /* (map_pictures_render.c, an Apple-build unit) */
#endif
/* a game, not the main menu's level or one a map picture is taken in, is running (debug.test_input_from = "game"; game thread only) */
int menu_test_game_ready(void)
{
#ifdef HALO_IOS
	if (map_pictures_render_active())
		return FALSE;
#endif
	return menu_test_game_time_exists() && menu_test_game_in_progress() && !main_port_main_menu_loaded();
}

/* (game thread only: it reads the text boxes the thread that renders them resizes) */
int menu_test_focus_text(char *text, int size)
{
	struct widget_instance *screen = ui_widget_port_active_screen(0);
	struct widget_instance *focused, *box = NULL;
	struct widget_instance *chain[16];
	int depth = 0, index;
	wchar_t const *wide;

	if (!screen || size < 2)
		return 0;
	/* the focus chain, screen to deepest focused widget */
	for (focused = screen->focused_child; focused && depth < 16; focused = focused->focused_child)
		chain[depth++] = focused;
	/* the row is the focused child of a list (a column list or a spinner list): its label is its first text box; with no list in
	the chain, the deepest focused widget that has a text box under it */
	for (index = 0; index < depth && !box; index++)
	{
		if (chain[index]->parent && (chain[index]->parent->type == 2 || chain[index]->parent->type == 3))
			box = chain[index]->type == 1 && chain[index]->parameters.text_box.text && chain[index]->parameters.text_box.text[0] ?
				chain[index] : first_text_box(chain[index]);
	}
	if (!box && depth)   /* no list in the chain: the deepest focused widget's own text, never an ancestor's */
		box = first_text_box(chain[depth - 1]);
	if (!box)
		return 0;
	wide = box->parameters.text_box.text;
	for (index = 0; wide[index] && index < size - 1; index++)
		text[index] = wide[index] < 128 ? (char)wide[index] : '?';
	text[index] = 0;
	return 1;
}

/* the text box's own text (as the server list sets its items'), in a
buffer of length characters; the block is resized on every call, because
the renderer resizes a text box's text to its string's exact length, so a
block made earlier may be smaller than length (copying into it would write
over the next block's header) */
static void text_set_length(struct widget_instance *text_box, wchar_t const *text, short length)
{
	if (!text_box)
		return;
	text_box->parameters.text_box.text = ui_widget_realloc(text_box->parameters.text_box.text,
		length * sizeof(wchar_t), __FILE__, __LINE__);
	if (text_box->parameters.text_box.text)
	{
		ustrncpy(text_box->parameters.text_box.text, text, length - 1);
		text_box->parameters.text_box.text[length - 1] = 0;
	}
}

static void text_set(struct widget_instance *text_box, wchar_t const *text)
{
	text_set_length(text_box, text, ROW_TEXT_LENGTH);
}

/* the string catalog's string for an entry of tools/code_text.py; NULL where the menus are not built or do not hold it */
static wchar_t const *code_text_string(int entry)
{
	long tag_index = entry >= 0 ? tag_loaded('ustr', HALO_CODE_TEXT_LIST) : NONE;

	return tag_index != NONE && entry < unicode_string_list_definition_get(tag_index)->strings.count ?
		unicode_string_list_get_string(tag_index, (short)entry) : NULL;
}

/* a line that code shows (tools/code_text.py): the catalog's string for this English, so a translation reaches it; the
English itself where there is none, or for text that is not the catalog's */
static void code_text_show(char const *english, wchar_t *text, short size)
{
	wchar_t const *string = code_text_string(halo_code_text_find(english));

	if (string)
	{
		ustrncpy(text, string, size - 1);
		text[size - 1] = 0;
	}
	else
		usnprintf(text, size - 1, L"%hs", english);
}

/* one of our string lists' strings, on one line (its line breaks spaces) */
static void string_get(char const *list, short index, wchar_t *text)
{
	long tag_index = tag_loaded('ustr', list);
	wchar_t const *string = tag_index != NONE ? unicode_string_list_get_string(tag_index, index) : NULL;
	long length = 0;

	for (; string && *string && length < ROW_TEXT_LENGTH - 1; string++)
	{
		wchar_t character = *string == '\r' || *string == '\n' ? ' ' : *string;

		if (character != ' ' || (length && text[length - 1] != ' '))
			text[length++] = character;
	}
	while (length && text[length - 1] == ' ')
		length--;
	text[length] = 0;
}

/* the list's row that has the focus, else NONE (its buttons) */
static short focused_row(struct widget_instance *list)
{
	struct widget_instance *child;
	short index = 0;

	for (child = list->child; child && index < MAXIMUM_ROWS; child = child->next, index++)
	{
		if (child == list->focused_child)
			return ui_widget_port_list_row(child) ? index : NONE;
	}
	return NONE;
}

static void focus_row(struct widget_instance *list, short row)
{
	struct widget_instance *child = list->child;
	short index;

	for (index = 0; child && child->next && index < row; index++)
		child = child->next;
	if (row == NONE)
	{
		/* (its buttons: the last child) */
		while (child && child->next)
			child = child->next;
	}
	if (child)
	{
		focus_child(list, child);
		/* (the list's index is the logical row, not the child's place: 0 for its buttons, which are the last child) */
		list->parameters.list.selected_index = row == NONE ? 0 : row;
	}
}

/* shows the first count rows, with their texts, the arrows on the one that
has the focus, and no scroll buttons (the rows are enough) */
static void rows_update(struct widget_instance *list, short count, void (*row_text)(short row, wchar_t *text))
{
	struct widget_instance *row;
	short index = 0;

	for (row = list->child; row && index < MAXIMUM_ROWS; row = row->next, index++)
	{
		wchar_t text[ROW_TEXT_LENGTH];
		struct widget_instance *arrows = named(row, "list_item_arrows", 0);

		if (!ui_widget_port_list_row(row))
			break;
		row->visible = index < count;
		if (index < count)
		{
			row_text(index, text);
			text_set(named(row, "list_item_text", 0), text);
		}
		if (arrows)
			arrows->visible = row == list->focused_child;
		if (named(row, "scroll_up_button", 0))
			named(row, "scroll_up_button", 0)->visible = FALSE;
		if (named(row, "scroll_down_button", 0))
			named(row, "scroll_down_button", 0)->visible = FALSE;
	}
}

/* player 1's profile, read again (the active one, else the one last used,
else the first), on the controller; FALSE if there is none */
static boolean campaign_profile(short controller, struct player_profile *profile)
{
	long profile_index = player_ui_get_active_player_profile_index(0);

	if (profile_index == NONE || !player_profile_get(profile_index, profile))
	{
		profile_index = player_ui_get_player1_last_used_profile_index();
		if (profile_index == NONE || !player_profile_get(profile_index, profile))
		{
			word count = 1;

			profile_index = NONE;
			player_profiles_enumerate_available_to_local_player_index(NONE, &count, &profile_index, FALSE);
			if ((short)count <= 0 || profile_index == NONE || !player_profile_get(profile_index, profile))
				return FALSE;
		}
	}
	player_ui_set_active_player_profile(0, profile_index, profile);
	if (player_spawn_count < 2)
		player_ui_set_single_player_local_player_controller(0, controller);
	return TRUE;
}

/* probe-region: map set */
/* what the game's SELECT DIFFICULTY screen does with the difficulty chosen: set by the flow that opens it (never
read off the screen's name), and back to START wherever a flow begins or leaves */
enum
{
	DIFFICULTY_NEXT_START,
	DIFFICULTY_NEXT_SERVER_SETUP,
};
static struct
{
	short next;
	char map_name[256];
} difficulty_next;

/* back to START wherever a flow begins or leaves, with no map left over for a later disc level to start */
static void difficulty_next_reset(void)
{
	difficulty_next.next = DIFFICULTY_NEXT_START;
	difficulty_next.map_name[0] = 0;
}

/* the next solo map, set without starting it: main_set_map_name queues an immediate map change once a ui map is
loaded, so a menu that only names the map for a later step defers it (as the disc's handlers do). The one place menu
code sets the map; `start` is for the step that really starts the game. */
void ui_widget_port_set_solo_map(char const *map_name, boolean defer)
{
	main_set_map_name(map_name);
	if (defer)
		main_defer_map_map_change();
}

/* the map SELECT DIFFICULTY's start plays: the custom map the picker chose, else the disc's own level. The name is
consumed here, at the point of use, so a later disc start (a new campaign) never replays a stale custom map. */
char const *ui_widget_port_start_map_name(char const *disc_map_name)
{
	static char taken[sizeof(difficulty_next.map_name)];

	if (!difficulty_next.map_name[0])
		return disc_map_name;
	memcpy(taken, difficulty_next.map_name, sizeof(taken));
	difficulty_next.map_name[0] = 0;
	return taken;
}

/* a flow that names a disc map itself (a new campaign) drops everything an earlier flow left for SELECT DIFFICULTY:
the custom map of a solo start, and the step a host's picker declared when the menus were torn down under that screen
(a join, a lost connection) before its start or the picker's back ran */
void ui_widget_port_forget_solo_map(void)
{
	difficulty_next_reset();
}

/* the map a solo game is played in, for the game's SELECT DIFFICULTY screen to start */
static void campaign_select_map(char const *map_name, short controller)
{
	if (player_spawn_count < 2)
		player_ui_set_single_player_local_player_controller(0, controller);
	ui_widget_port_set_solo_map(map_name, TRUE);
	strncpy(difficulty_next.map_name, map_name, sizeof(difficulty_next.map_name) - 1);
	difficulty_next.map_name[sizeof(difficulty_next.map_name) - 1] = 0;
	ui_play_audio_feedback_sound(SOUND_FORWARD);
}

/* probe-region-end: map set */

static boolean campaign_fail(void)
{
	ui_play_audio_feedback_sound(SOUND_ERROR);
	return FALSE;
}

/* the description's level: its name, picture and words */
static void level_description(struct widget_instance *description, char const *prefix, short level)
{
	char name[64];
	struct widget_instance *widget;

	snprintf(name, sizeof(name), "%s_right_name", prefix);
	if ((widget = named(description, name, 0)) != NULL)
		widget->parameters.text_box.string_list_index = level;
	snprintf(name, sizeof(name), "%s_right_pic", prefix);
	if ((widget = named(description, name, 0)) != NULL)
		widget->animation.current_frame_index = level;
	snprintf(name, sizeof(name), "%s_right_data", prefix);
	if ((widget = named(description, name, 0)) != NULL)
		widget->parameters.text_box.string_list_index = level;
}

/* player 1's profile's name (the active one, else the one used last: the
main menu clears the active ones), on the descriptions'
current_profile_name */
static void profile_name_show(struct widget_instance *description)
{
	/* (the profile read from its file at most once a second) */
	static struct player_profile profile;
	static long read_index = NONE;
	static unsigned long read_time;
	long index = player_ui_get_active_player_profile_index(0);

	if (!description)
		return;
	if (index != NONE)
	{
		player_ui_get_active_player_profile(0, &profile);
		read_index = NONE;
	}
	else if ((index = player_ui_get_player1_last_used_profile_index()) == NONE)
		return;
	else if (index != read_index || system_milliseconds() - read_time > 1000)
	{
		read_index = NONE;
		if (!player_profile_get(index, &profile))
			return;
		read_index = index;
		read_time = system_milliseconds();
	}
	text_set(named(description, "current_profile_name", 0), profile.player_name);
}

/* ---- the Map screen's maps, of a kind: SINGLEPLAYER (the campaign's levels), MULTIPLAYER maps (the Xbox's),
CUSTOM SINGLEPLAYER or CUSTOM MULTIPLAYER maps (the Custom Edition maps of the custom_maps folder, by the scenario
type their files give: custom_edition_maps.c). The chip row over the strip chooses the kind (its family and source:
halo_ui_map_tabs.h). A singleplayer kind's map is hosted as network co-op, a multiplayer kind's as multiplayer maps
are. */

enum
{
	MAP_KIND_SINGLEPLAYER,
	MAP_KIND_MULTIPLAYER,
	MAP_KIND_CUSTOM_SINGLEPLAYER,
	MAP_KIND_CUSTOM_MULTIPLAYER,
	NUMBER_OF_MAP_KINDS
};

/* the list's numbered rows (the difficulty step's) */
#define MAP_LIST_ROWS 10

static void visible_set(struct widget_instance *widget, boolean visible);
short ui_widget_port_multiplayer_maps(char const *const **names, short *last_used);

/* the first of count entries shown, for the entry chosen to be in the middle */
static short map_rows_first(short chosen, short count)
{
	return (short)PIN(chosen - MAP_LIST_ROWS / 2, 0, MAX(count - MAP_LIST_ROWS, 0));
}

static void map_rows_focus(struct widget_instance *list, short first, short chosen)
{
	focus_row(list, (short)(chosen - first));
}

/* the numbered rows: count entries from *first's, scrolled on at their ends; the entry focused, NONE when the
buttons have the focus */
static short map_rows_update(struct widget_instance *list, short *first, short count,
	void (*entry_text)(short entry, wchar_t *text))
{
	short shown = (short)MIN(count, MAP_LIST_ROWS);
	short row = focused_row(list), index = 0;
	struct widget_instance *child;

	if (row != NONE && row == shown - 1 && *first + shown < count)
	{
		(*first)++;
		focus_row(list, --row);
	}
	else if (row == 0 && *first > 0)
	{
		(*first)--;
		focus_row(list, ++row);
	}
	for (child = list->child; child; child = child->next, index++)
	{
		wchar_t text[ROW_TEXT_LENGTH];

		if (!ui_widget_port_list_row(child))
			break;
		child->visible = index < shown;
		if (index < shown)
		{
			entry_text((short)(*first + index), text);
			text_set(named(child, "list_item_text", 0), text);
		}
		/* (the arrows show on the focused row while the list holds the screen's focus: not under a chip row) */
		visible_set(named(child, "list_item_arrows", 0), child == list->focused_child &&
			(!list->parent || list->parent->focused_child == list));
		visible_set(named(child, "scroll_up_button", 0), FALSE);
		visible_set(named(child, "scroll_down_button", 0), FALSE);
	}
	return row == NONE || row >= shown ? NONE : (short)(*first + row);
}

/* the Xbox's multiplayer maps: the first of the multiplayer maps
(ui_widget_port_multiplayer_maps), which go on with the Custom Edition ones */
static short xbox_multiplayer_map_count(short multiplayer_map_count)
{
	return (short)MAX(multiplayer_map_count - custom_edition_maps_count(FALSE), 0);
}

static void multiplayer_map_text(short map, wchar_t *text)
{
	string_get("pc\\xbox\\main_menu\\mp_map_list", map, text);
}

/* a Custom Edition map's name (the menus find its name, picture and
description by its display index: custom_edition_maps.c) */
static void custom_map_text(boolean campaign, short map, wchar_t *text)
{
	wchar_t const *name = custom_edition_maps_name(custom_edition_maps_display_index_of(campaign, map));

	ustrncpy(text, name ? name : L"", ROW_TEXT_LENGTH - 1);
	text[ROW_TEXT_LENGTH - 1] = 0;
}

static void custom_campaign_map_text(short map, wchar_t *text)
{
	custom_map_text(TRUE, map, text);
}

static void custom_multiplayer_map_text(short map, wchar_t *text)
{
	custom_map_text(FALSE, map, text);
}

/* the description's map (each list's has both kinds' widgets): a campaign
level's picture, name and words (level_description sets them), or a map's
by its display index (a multiplayer map's, or a Custom Edition map's), or
(both NONE) neither */
static void map_description_show(struct widget_instance *description, short level, short map)
{
	struct widget_instance *widget;

	visible_set(named(description, "replay_level_right_name", 0), level != NONE);
	visible_set(named(description, "replay_level_right_pic", 0), level != NONE);
	visible_set(named(description, "replay_level_right_data", 0), level != NONE);
	visible_set(named(description, "mp_map_right_name", 0), map != NONE);
	visible_set(named(description, "mp_map_right_pic", 0), map != NONE);
	visible_set(named(description, "mp_map_right_data", 0), map != NONE);
	if (map == NONE)
		return;
	if ((widget = named(description, "mp_map_right_name", 0)) != NULL)
		widget->parameters.text_box.string_list_index = map;
	if ((widget = named(description, "mp_map_right_pic", 0)) != NULL)
		widget->animation.current_frame_index = map;
	if ((widget = named(description, "mp_map_right_data", 0)) != NULL)
		widget->parameters.text_box.string_list_index = map;
}

/* the Map screen's entries of a kind (its difficulties aside) */
static short map_kind_count(short kind, short multiplayer_map_count)
{
	switch (kind)
	{
	case MAP_KIND_SINGLEPLAYER:
		return NUMBER_OF_SINGLE_PLAYER_LEVELS;
	case MAP_KIND_MULTIPLAYER:
		return xbox_multiplayer_map_count(multiplayer_map_count);
	case MAP_KIND_CUSTOM_SINGLEPLAYER:
		return custom_edition_maps_count(TRUE);
	default:
		return custom_edition_maps_count(FALSE);
	}
}

/* the display index of a multiplayer or Custom Edition kind's entry, for its
description (map_description_show) */
static short map_kind_display_index(short kind, short entry)
{
	switch (kind)
	{
	case MAP_KIND_CUSTOM_SINGLEPLAYER:
		return custom_edition_maps_display_index_of(TRUE, entry);
	case MAP_KIND_CUSTOM_MULTIPLAYER:
		return custom_edition_maps_display_index_of(FALSE, entry);
	default:
		return entry;
	}
}

/* the level name of a Custom Edition kind's entry, or NULL */
static char const *custom_map_level_name(short kind, short entry)
{
	return custom_edition_maps_level_name(map_kind_display_index(kind, entry));
}

/* the settings' screens (tools/port_settings.py): every spinner of a
setting in the screen */
static void settings_each(struct widget_instance *widget, boolean (*visit)(struct widget_instance *spinner,
	struct pc_menu_setting *setting))
{
	struct widget_instance *child;

	for (child = widget->child; child; child = child->next)
	{
		struct pc_menu_setting *setting = child->type == 2 && !spinner_item(child) ?
			pc_menu_setting_get(child->definition_tag_index) : NULL;

		if (setting)
			visit(child, setting);
		else
			settings_each(child, visit);
	}
}

static struct widget_instance *screen_of(struct widget_instance *widget)
{
	while (widget->parent)
		widget = widget->parent;
	return widget;
}

/* "port settings save" (OK): those changed written, and applied */
static boolean setting_changed_save(struct widget_instance *spinner, struct pc_menu_setting *setting)
{
	short index = spinner->parameters.list.selected_index;

	if (index < 0 || index >= setting->value_count || index == setting->loaded_index)
		return TRUE;
#ifdef HALO_IOS
	/* (Apple builds) internet play turned on: the player is first told what
	it reaches and asked (halo_internet.h), and the answer writes the
	setting, so the switch shows off again until then (menu_internet_play_on
	shows it on). Not asked when it already runs: turned off earlier this
	time, which only takes effect at the next start */
	if (!strcmp(setting->setting, "network.online") && !strcmp(setting->values[index], "true") && !p2p_running())
	{
		platform_log("menus: network.online = true wanted; asking first");
		spinner->parameters.list.selected_index = setting->loaded_index;
		platform_internet_play_request();
		return TRUE;
	}
#endif
	if (!setting_write(setting->setting, setting->values[index]))
	{
		platform_log("menus: could not set %s", setting->setting);
		return FALSE;
	}
	platform_log("menus: %s = %s", setting->setting, setting->values[index]);
#ifdef HALO_IOS
	/* (Apple builds) internet play turned on starts now. Turned off, the menus act on the setting at once (the
	rows go gray, hosting and joining refuse); p2p itself has no stop, but nothing the player does depends on it,
	so no restart message */
	if (!strcmp(setting->setting, "network.online") && !strcmp(setting->values[index], "true"))
		xnet_start_internet_play();
#endif
#ifdef HALO_IOS
	if (!strcmp(setting->setting, "host.cloud_saves"))
		return setting_load(spinner);
#endif
	setting->loaded_index = index;
	return TRUE;
}

/* player_ui_save_profile ends editing. Reopen the saved profile so the
hub and its subpages keep using the same edit session after each change. */
static boolean profile_save_now(void)
{
	long index = player_ui_get_edit_profile_index();
	boolean result;

	if (!player_ui_get_edit_player_profile() || index == NONE)
		return FALSE;
	if (!player_ui_edit_profile_is_dirty())
		return TRUE;
	result = player_ui_save_profile();
	player_ui_begin_editing_profile(index);
	return result;
}

boolean pc_menu_profile_auto_save_enabled(void)
{
	return TRUE;
}

/* The native Xbox hub's Back handler calls this before ending editing.
Playlist editing has its own handler and keeps its explicit save behavior. */
boolean pc_menu_profile_save_on_back(void)
{
	return !pc_menu_profile_auto_save_enabled() || !player_ui_get_edit_player_profile() || profile_save_now();
}

boolean ui_widget_port_open(struct widget_instance *widget, char const *name, boolean *widget_deleted);
struct widget_instance *ui_widget_port_active_screen(short local_player_index);

/* the screen a new profile's name was asked for (pc_menu_profile_prompt_begin; empty for none), and the name the
keyboard edits: a buffer of its own, so a confirmed name is known to answer this question and no other
(pc_menu_profile_name_saved) */
/* probe-region: profile_prompt_state */
static struct
{
	char screen[256];
	wchar_t name[12];
} profile_prompt;
/* probe-region-end: profile_prompt_state */

boolean pc_menu_profile_prompt_begin(char const *screen_name)
{
	wchar_t name[128];

	pc_menu_profile_prompt_end();
	if (virtual_keyboard_active() || strlen(screen_name) >= sizeof(profile_prompt.screen))
		return FALSE;
	/* (the name offered is the first unused "New###", as the main menu's items offer: "new campaign chosen") */
	saved_game_file_get_useable_untitled_profile_name(name);
	ustrncpy(profile_prompt.name, name, NUMBEROF(profile_prompt.name) - 1);
	profile_prompt.name[NUMBEROF(profile_prompt.name) - 1] = L'\0';
	if (!virtual_keyboard_launch(profile_prompt.name, sizeof(profile_prompt.name), 8))
		return FALSE;
	strcpy(profile_prompt.screen, screen_name);
	platform_log("menus: %s edits the profile and there is none: asking for a new one's name", screen_name);
	return TRUE;
}

void pc_menu_profile_prompt_end(void)
{
	profile_prompt.screen[0] = '\0';
}

/* a confirmed name (pc_menu_profile_name_saved) that answers the question: the profile is made, it is player 1's (as
the main menu's new profile is: "new campaign decision"), and the screen opens on it, in place of the one below,
which BACK returns to. FALSE for a name typed for anything else. */
boolean pc_menu_profile_prompt_answer(wchar_t const *name)
{
	char screen[sizeof(profile_prompt.screen)];
	struct player_profile profile;
	struct widget_instance *focus;
	boolean deleted = FALSE;
	long index;

	if (!profile_prompt.screen[0] || name != profile_prompt.name)
		return FALSE;
	strcpy(screen, profile_prompt.screen);
	pc_menu_profile_prompt_end();
	index = player_profile_new(0, profile_prompt.name);
	if (index == NONE || !player_profile_get(index, &profile))
	{
		platform_log("menus: the new profile could not be made");
		ui_play_audio_feedback_sound(SOUND_ERROR);
		return TRUE;
	}
	player_ui_set_active_player_profile(0, index, &profile);
	if (!pc_menu_profile_edit_begin(FALSE) || !(focus = ui_widget_port_active_screen(0)))
		return TRUE;
	/* (from the row chosen, so BACK comes back to it) */
	while (focus->focused_child)
		focus = focus->focused_child;
	if (!ui_widget_port_open(focus, screen, &deleted))
		platform_log("menus: %s could not open on the new profile", screen);
	return TRUE;
}

/* virtual_keyboard.c calls this only after a name passes confirmation.
The buffer identity excludes gametype names and other keyboard dialogs. */
void pc_menu_profile_name_saved(wchar_t const *name)
{
	struct player_profile *profile = player_ui_get_edit_player_profile();

	if (pc_menu_profile_prompt_answer(name))
		return;
	if (pc_menu_profile_auto_save_enabled() && profile && name == profile->player_name && !profile_save_now())
		platform_log("menus: could not save the profile's name");
}

/* Xbox spinners run this after the engine steps them, for d-pad, stick,
keyboard, and pointer input alike. The loaded index also suppresses repeat
writes and keeps Internet Play's ask-first reset intact. */
static boolean setting_apply_now(struct widget_instance *spinner, struct pc_menu_setting *setting)
{
	short loaded = setting->loaded_index;
	short index = spinner->parameters.list.selected_index;

	if (index < 0 || index >= setting->value_count || index == loaded)
		return TRUE;
	/* a row whose value never read (setting_load: no profile being edited, a
	setting the build does not have) has nothing it can save to: refused,
	logged and put back on the value it showed, so it never shows a change
	that was not written */
	if (loaded == NONE)
	{
		platform_log("menus: %s not saved: its row never read its value", setting->setting);
		spinner->parameters.list.selected_index = 0;
		return FALSE;
	}
	if (!setting_changed_save(spinner, setting))
		return FALSE;
	if (spinner->parameters.list.selected_index != index)
		return TRUE;
	if (!strncmp(setting->setting, "profile.", 8) && !profile_save_now())
	{
		setting->loaded_index = loaded;
		return FALSE;
	}
	if (strcmp(screen_of(spinner)->name, "video_settings_screen"))
		platform_display_apply();
	return TRUE;
}

/* "port settings defaults apply" */
static boolean setting_default_show(struct widget_instance *spinner, struct pc_menu_setting *setting)
{
	char text[300];

	if (setting_text(setting->setting, text, sizeof(text), TRUE))
		spinner->parameters.list.selected_index = setting_value_index(setting, text);
	return TRUE;
}

/* "port settings help": the line of the row chosen (by its label's string:
the buttons' is the first) */
static void settings_help(struct widget_instance *list)
{
	struct widget_instance *help = list->parameters.list.extended_description;
	struct widget_instance *row = list->focused_child;
	short index = 0;

	pc_menu_display_rate_refresh();
	if (!help)
		return;
	if (row && row->child && row->child->type == 1 && strncmp(row->name, "button", 6))
	{
		short label = pc_menu_string_index(row->child->definition_tag_index);

		if (label != NONE)
			index = label + 1;
	}
	help->parameters.text_box.string_list_index = index;
}

/* The host copies status into guest memory; its pointer cannot cross the ABI. */
static void cloud_saves_status_show(struct widget_instance *widget)
{
#ifdef HALO_IOS
	char status[160];
	wchar_t text[160];

	host_sdl_cloud_saves_status(status, sizeof(status));
	halo_menus_utf16(status, (unsigned short *)text, NUMBEROF(text));
	text_set_length(widget, text, NUMBEROF(text));
#else
	(void)widget;
#endif
}

/* "port about version" and "port about build": the About screen's rows, the app's version and its build number.
The host copies them into guest memory, as the cloud saves' status does */
static void about_text_show(struct widget_instance *widget, boolean build)
{
#ifdef HALO_IOS
	char shown[80], version[64];
	wchar_t text[80];

	if (build)
		host_sdl_app_build(shown, sizeof(shown));
	else
	{
		host_sdl_app_version(version, sizeof(version));
		snprintf(shown, sizeof(shown), "VISR %s", version);
	}
	halo_menus_utf16(shown, (unsigned short *)text, NUMBEROF(text));
	text_set_length(widget, text, NUMBEROF(text));
#else
	(void)widget, (void)build;
#endif
}

/* "port send log status": the About screen's SEND LOG row's value, the upload's progress, its code or why it failed
(host_log_send.m) */
static void send_log_status_show(struct widget_instance *widget)
{
#ifdef HALO_IOS
	char shown[96];
	wchar_t text[96];

	host_sdl_send_log_status(shown, sizeof(shown));
	halo_menus_utf16(shown, (unsigned short *)text, NUMBEROF(text));
	text_set_length(widget, text, NUMBEROF(text));
#else
	(void)widget;
#endif
}

/* ---------- the graphics modes (display.graphics): the settings hub's GRAPHICS row, and the mode's row and the
CRT effect's in Video Settings and on the GRAPHICS screen (tools/port_settings.py) */

/* "port graphics state": the settings hub's status line "Graphics: <Mode>" while GRAPHICS is chosen (the word, in the
profile name's place) */
static void graphics_state_show(struct widget_instance *widget)
{
	char name[16];
	wchar_t text[16];

	snprintf(name, sizeof(name), "%s", config_graphics_mode_name());
	name[0] = (char)toupper((unsigned char)name[0]);
	halo_menus_utf16(name, (unsigned short *)text, NUMBEROF(text));
	text_set_length(widget, text, NUMBEROF(text));
}

/* "port hub status" on the settings hub's list: the mode's word where the profile's name is while GRAPHICS is the
row chosen, else the profile's name */
static void hub_status_show(struct widget_instance *list)
{
	struct widget_instance *screen = screen_of(list);
	struct widget_instance *profile = named(screen, "profile_label", 0);
	struct widget_instance *mode = named(screen, "graphics_label", 0);
	boolean on_graphics = list->focused_child && !strcmp(list->focused_child->name, "graphics");

	if (!mode)
		return;
	mode->visible = on_graphics;
	if (profile)
		profile->visible = !on_graphics;
}

/* the mode the screen's mode row shows (enum graphics_mode), or NONE */
static short graphics_mode_shown(struct widget_instance *list)
{
	struct widget_instance *spinner = named(list, "graphics_spinner", 0);
	struct pc_menu_setting *setting = spinner ? pc_menu_setting_get(spinner->definition_tag_index) : NULL;
	short index = spinner ? spinner->parameters.list.selected_index : NONE;

	if (!setting || index < 0 || index >= setting->value_count)
		return NONE;
	index = (short)graphics_mode_parse(setting->values[index]);
	return index < 0 ? NONE : index;
}

/* whether the mode replaces the setting's own value: the game's answer for the mode in force (which has Hardcore
acting as Classic in head-tracked stereo), else the table's for the mode the row shows before it is saved */
static boolean graphics_replaces(short mode, char const *setting)
{
	if (mode == config_graphics_mode())
		return config_graphics_replaces(setting) != NULL;
	return graphics_mode_value(mode, setting) != NULL;
}

/* The row stays focusable; ui_widget.c rejects edits before dispatching to its hidden spinner. Read the mode
shown on this screen so an unsaved mode choice locks and unlocks the controls immediately. */
boolean ui_widget_port_graphics_locked(struct widget_instance *widget)
{
	struct widget_instance *row = widget->type == 2 ? widget->parent : widget;
	struct widget_instance *part;
	short mode;

	if (!row || !row->parent || strncmp(row->name, "op_", 3))
		return FALSE;
	mode = graphics_mode_shown(row->parent);
	if (mode == NONE)
		return FALSE;
	for (part = row->child; part; part = part->next)
	{
		struct pc_menu_setting *setting = part->type == 2 && !spinner_item(part) ?
			pc_menu_setting_get(part->definition_tag_index) : NULL;

		if (setting && graphics_replaces(mode, setting->setting))
			return TRUE;
	}
	return FALSE;
}

/* the Apple Vision Pro's host (menu_platform.h), where a stereo view cannot be the Xbox's 4:3 picture */
static boolean graphics_in_vr(void)
{
	return halo_host_visionos() ? TRUE : FALSE;
}

/* what the device is called in a row's help (menu_platform.h's host variables) */
static char const *graphics_device_name(void)
{
	char const *mac = getenv("HALO_HOST_MAC"), *tv = getenv("HALO_HOST_TVOS");

	if (mac && !strcmp(mac, "1"))
		return "Mac";
	if (tv && !strcmp(tv, "1"))
		return "Apple TV";
	if (graphics_in_vr())
		return "Apple Vision Pro";
	return getenv("HALO_HOST_PHONE_SCALE") ? "iPhone" : "iPad";
}

/* Help uses the same carriage-return line breaks as draw_string.c's parser. */
static void graphics_help_text(struct widget_instance *help, char const *message)
{
	char wrapped[240];
	wchar_t text[240];
	short column = 0, last_space = NONE, index;

	snprintf(wrapped, sizeof(wrapped), "%s", message);
	for (index = 0; wrapped[index]; index++, column++)
	{
		if (wrapped[index] == ' ')
			last_space = index;
		if (column >= 48 && last_space != NONE)
		{
			wrapped[last_space] = '\r';
			column = (short)(index - last_space);
			last_space = NONE;
		}
	}
	halo_menus_utf16(wrapped, (unsigned short *)text, NUMBEROF(text));
	text_set_length(help, text, NUMBEROF(text));
}

/* the help of a row the mode fixes: what it is fixed to, from the mode's table */
static void graphics_fixed_help(struct widget_instance *help, short mode, char const *setting, char const *value)
{
	char message[200], name[16];
	char const *what = !strcmp(setting, "display.frame_rate") ? "Fixed to %s FPS in %s mode." :
		"Fixed to %s in %s mode.";

	snprintf(name, sizeof(name), "%s", graphics_mode_names[mode]);
	name[0] = (char)toupper((unsigned char)name[0]);
	snprintf(message, sizeof(message), what, value, name);
	graphics_help_text(help, message);
}

/* the mode's and the CRT effect's rows apply as the player moves through them: a value shown that differs from the
one in force is written at once, so the game behind the menu draws it on the next frame (and SAVE has nothing left
to write for them, nor CANCEL anything to undo) */
static void graphics_apply_shown(struct widget_instance *list)
{
	char const *const names[] = { "graphics_spinner", "crt_effect_spinner" };
	short which;

	for (which = 0; which < NUMBEROF(names); which++)
	{
		struct widget_instance *spinner = named(list, names[which], 0);
		struct pc_menu_setting *setting = spinner ? pc_menu_setting_get(spinner->definition_tag_index) : NULL;
		short index = spinner ? spinner->parameters.list.selected_index : NONE;

		if (!setting || setting->loaded_index == NONE || index < 0 || index >= setting->value_count ||
			index == setting->loaded_index)
			continue;
		if (!config_write(setting->setting, setting->values[index]))
		{
			platform_log("menus: could not write %s to config.toml", setting->setting);
			continue;
		}
		setting->loaded_index = index;
		platform_log("menus: %s = %s (now)", setting->setting, setting->values[index]);
	}
}

/* "port settings help" on a screen with the mode's row: the CRT effect's row only while Hardcore is shown (the
list's window closes the rows below it up); a setting the mode shown fixes shown as its value in force in the row's
value place (its spinner hidden, so it does not change; its row can still be chosen, for its help); a setting the
device's profile sets, which the player has not chosen, shown at the profile's campaign value; and, in the help's
place, the help of the mode while its row is chosen, or of a fixed or profile-set row while it is */
static void graphics_rows_show(struct widget_instance *list)
{
	short mode = graphics_mode_shown(list);
	struct widget_instance *help = list->parameters.list.extended_description;
	struct widget_instance *mode_help = named(screen_of(list), "graphics_help", 0);
	struct widget_instance *row_help = named(screen_of(list), "row_help", 0);
	struct widget_instance *crt = named(list, "op_crt_effect", 0);
	struct widget_instance *row;
	boolean on_mode, row_helped = FALSE;

	if (mode == NONE)
		return;
	graphics_apply_shown(list);
	if (crt)
	{
		crt->visible = mode == GRAPHICS_MODE_HARDCORE;
		if (!crt->visible && list->focused_child == crt)
		{
			/* (the mode's row, the list's first) */
			focus_child(list, list->child);
		}
	}
	for (row = list->child; row; row = row->next)
	{
		struct widget_instance *spinner = NULL, *replaced = NULL, *part;
		struct pc_menu_setting *setting = NULL;
		boolean replaces;

		if (strncmp(row->name, "op_", 3))
			continue;
		/* column_list_update runs before event navigation. Match the outline to the focus used for help
		during this draw, including when hiding the CRT row moves focus back to GRAPHICS. */
		if (row->animation.number_of_sprite_frames == 2)
			row->animation.current_frame_index = ui_widget_list_draws_focus(list, row == list->focused_child) ? 1 : 0;
		for (part = row->child; part; part = part->next)
		{
			if (strstr(part->name, "_replaced"))
				replaced = part;
			else if (part->type == 2 && !spinner_item(part) && !setting)
			{
				setting = pc_menu_setting_get(part->definition_tag_index);
				spinner = part;
			}
		}
		if (!setting || !strcmp(setting->setting, "display.graphics"))
			continue;
		replaces = replaced && graphics_replaces(mode, setting->setting);
		if (replaced)
		{
			replaced->visible = replaces;
			spinner->visible = !replaces;
			/* Keep the row focusable so its fixed-value help is reachable. */
			row->disabled = FALSE;
		}
		if (replaces)
		{
			char value[64];
			char const *table = graphics_mode_value(mode, setting->setting);

			/* (Hardcore acting as Classic in stereo: the setting's own value stands) */
			if (table)
				snprintf(value, sizeof(value), "%s", table);
			else if (!config_text(setting->setting, value, sizeof(value)))
				value[0] = 0;
			replaced->parameters.text_box.string_list_index = setting_value_index(setting, value);
			if (row == list->focused_child && row_help)
			{
				graphics_fixed_help(row_help, mode, setting->setting, value);
				row_helped = TRUE;
			}
		}
		else if (config_profile_sets(setting->setting) && !config_explicit(setting->setting))
		{
			char campaign[64];

			if (config_default(setting->setting, campaign, sizeof(campaign)))
			{
				short index = setting_value_index(setting, campaign);

				/* (until the player turns it, the spinner shows the profile's campaign value, as it was loaded) */
				if (spinner->parameters.list.selected_index == setting->loaded_index)
				{
					spinner->parameters.list.selected_index = index;
					setting->loaded_index = index;
				}
				if (row == list->focused_child && row_help && spinner->parameters.list.selected_index == index)
				{
					char message[200];

					snprintf(message, sizeof(message), "Optimized setting for your %s. Certain modes like "
						"Multiplayer or Co-Op may change this for better performance.", graphics_device_name());
					graphics_help_text(row_help, message);
					row_helped = TRUE;
				}
			}
		}
	}
	on_mode = list->focused_child && !strcmp(list->focused_child->name, "op_graphics");
	if (row_help)
		row_help->visible = row_helped;
	if (mode_help && help)
	{
		mode_help->visible = on_mode;
		help->visible = !on_mode && !row_helped;
		/* (the string after the three modes': Hardcore's with a note, as it draws as Classic in VR) */
		mode_help->parameters.text_box.string_list_index = mode == GRAPHICS_MODE_HARDCORE && graphics_in_vr() ?
			NUMBER_OF_GRAPHICS_MODES : mode;
	}
}

/* Audio Setup's rows hidden by state (tools/port_settings.py): with Sound off the volumes and Music have nothing
to set, and with Music off its volume has none; the list passes over a hidden row, and the focus on one goes to
the Sound row, which is always there */
static boolean audio_spinner_is(struct widget_instance *list, char const *name, char const *value)
{
	struct widget_instance *spinner = named(list, name, 0);
	struct pc_menu_setting *setting = spinner ? pc_menu_setting_get(spinner->definition_tag_index) : NULL;
	short index = spinner ? spinner->parameters.list.selected_index : -1;

	return setting && index >= 0 && index < setting->value_count && !strcmp(setting->values[index], value);
}

static void audio_rows_show(struct widget_instance *list)
{
	struct widget_instance *volume = named(list, "op_volume", 0), *effects = named(list, "op_effects_volume", 0);
	struct widget_instance *music = named(list, "op_music_enabled", 0), *music_volume = named(list, "op_music_volume", 0);
	struct widget_instance *row;
	boolean sound, music_on;

	if (!volume || !effects || !music || !music_volume || !named(list, "enabled_spinner", 0))
		return;
	sound = audio_spinner_is(list, "enabled_spinner", "true");
	music_on = sound && audio_spinner_is(list, "music_enabled_spinner", "true");
	volume->visible = effects->visible = music->visible = sound;
	music_volume->visible = music_on;
	for (row = list->child; row; row = row->next)
	{
		if (row == list->focused_child && !row->visible)
		{
			focus_child(list, list->child);
		}
	}
}

/* Video Setup's Resolution and Window Size, in the one row's place
(tools/port_settings.py): the one the display mode shown uses (Window Size
the window's, Resolution fullscreen's and borderless's) is shown, and the
list passes over the other, which takes no focus while it is hidden */
static void video_rows_show(struct widget_instance *list)
{
	struct widget_instance *mode = named(list, "mode_spinner", 0);
	struct widget_instance *resolution = named(list, "op_resolution", 0);
	struct widget_instance *window_size = named(list, "op_window_size", 0);
	struct pc_menu_setting *setting = mode ? pc_menu_setting_get(mode->definition_tag_index) : NULL;
	struct widget_instance *shown;
	short index;

	if (!setting || !resolution || !window_size)
		return;
	index = mode->parameters.list.selected_index;
	shown = index >= 0 && index < setting->value_count && !strcmp(setting->values[index], "windowed") ?
		window_size : resolution;
	resolution->visible = shown == resolution;
	window_size->visible = shown == window_size;
	/* (the focus on the one hidden goes to the one shown: Defaults can
	change the mode while it has it) */
	if (list->focused_child == (shown == resolution ? window_size : resolution))
	{
		focus_child(list, shown);
	}
}

/* the game's player colors */
#define COLOR_COUNT 18

/* a list of more items than its rows: the row chosen kept off its ends
while there are more past them, the list moving instead; the item chosen,
or NONE (its buttons) */
static short list_scroll(struct widget_instance *list, short *first, short count, short rows)
{
	short row = focused_row(list);

	if (row == rows - 1 && *first + rows < count)
	{
		(*first)++;
		focus_row(list, --row);
	}
	else if (row == 0 && *first > 0)
	{
		(*first)--;
		focus_row(list, ++row);
	}
	return row == NONE || row >= rows ? NONE : (short)(*first + row);
}

/* ---------- Edit Profile Settings: its picture of Gamepad Setup, the
profile's button settings as the Xbox's Controller Setup shows them */

/* the picture's frames (the bitmap's: tools/port_settings.py's
BITMAP_FRAMES): Gamepad Setup's row's, as the list numbers its rows
(player_profile_edit_select_menu_update_extended_description), and after
the PC version's nine the Xbox's five of the button settings */
#define PROFILE_GAMEPAD_FRAME 2
#define PROFILE_FIRST_LAYOUT_FRAME 9
#define PROFILE_LAYOUT_FRAMES (_button_preset_swap_b_and_right_thumb + 1)

/* "port gamepad layout preview" (the picture's own): on Gamepad Setup's
row, the edited profile's button settings; the port's own (Bumper Jumper),
of which the Xbox has no picture, keeps the row's */
static void profile_gamepad_layout(struct widget_instance *picture)
{
	struct player_profile *profile = player_ui_get_edit_player_profile();
	short frame = picture->animation.current_frame_index;

	if (frame == PROFILE_GAMEPAD_FRAME ||
		(frame >= PROFILE_FIRST_LAYOUT_FRAME && frame < PROFILE_FIRST_LAYOUT_FRAME + PROFILE_LAYOUT_FRAMES))
	{
		byte preset = profile ? profile->controller_settings.button_preset : (byte)_button_preset_standard;

		picture->animation.current_frame_index = preset < PROFILE_LAYOUT_FRAMES ?
			(short)(PROFILE_FIRST_LAYOUT_FRAME + preset) : PROFILE_GAMEPAD_FRAME;
	}
}

/* ---------- Profiles: the player profiles, and a row to make one (as the
PC version's list has them, but by the Xbox's names for its spinner's
functions), for the lobby's ADD PLAYER list */

#define PROFILE_ROWS 11

static struct
{
	long indices[MAXIMUM_PROFILES];
	struct player_profile profiles[MAXIMUM_PROFILES];
	/* the profiles; the row after them makes a new one */
	short count;
	short first;
	short chosen;
} profile_list;

/* the profiles, read again when they are not those read last */
static void profile_list_read(boolean always)
{
	long indices[MAXIMUM_PROFILES];
	word count = MAXIMUM_PROFILES;
	short index, valid = 0;

	player_profiles_enumerate_available_to_local_player_index(NONE, &count, indices, FALSE);
	for (index = 0; index < (short)count; index++)
	{
		if ((unsigned long)indices[index] & PROFILE_VALID_BIT)
			indices[valid++] = indices[index];
	}
	if (!always && valid == profile_list.count &&
		!memcmp(indices, profile_list.indices, valid * sizeof(indices[0])))
	{
		return;
	}
	profile_list.count = 0;
	for (index = 0; index < valid; index++)
	{
		if (player_profile_get(indices[index], &profile_list.profiles[profile_list.count]))
			profile_list.indices[profile_list.count++] = indices[index];
	}
	profile_list.chosen = (short)PIN(profile_list.chosen, 0, profile_list.count);
}

static short profile_list_rows(void)
{
	return (short)MIN(profile_list.count + 1, PROFILE_ROWS);
}

static void profile_row_text(short row, wchar_t *text)
{
	short item = (short)(profile_list.first + row);

	if (item < profile_list.count)
	{
		ustrncpy(text, profile_list.profiles[item].player_name, MAXIMUM_PLAYER_PROFILE_NAME_LENGTH);
		text[MAXIMUM_PLAYER_PROFILE_NAME_LENGTH] = 0;
	}
	else
	{
		string_get("pc\\xbox\\main_menu\\player_profiles_select\\profile_description_labels", 4, text);
	}
}

static void visible_set(struct widget_instance *widget, boolean visible)
{
	if (widget)
		widget->visible = visible;
}

/* A legend's children change on every draw, so touch and controller input
can alternate without reopening the dialog. The button art is already ours. */
static void dialog_legend_update(struct widget_instance *widget)
{
	extern int controller_glyph_hidden(short player, short physical);
	extern short local_player_index_for_draw_string_and_hack_in_icons;
	short owner = widget->local_player_index == NONE ?
		local_player_index_for_draw_string_and_hack_in_icons : widget->local_player_index;
	boolean touch = controller_glyph_hidden(owner, BUTTON_A);
	struct widget_instance *child;

	for (child = widget->child; child; child = child->next)
	{
		char const *leaf = strrchr(child->name, '/');
		leaf = leaf ? leaf + 1 : child->name;
		child->visible = !strncmp(leaf, "touch_", 6) ? touch : !touch;
	}
}

/* "3wide player profile list update": the rows, and the profile chosen:
its name, colour, current level, best difficulty and controls */
void ui_widget_port_host_profile_poll(struct widget_instance *list);

static void profile_list_update(struct widget_instance *list)
{
	struct widget_instance *description = list->parameters.list.extended_description;
	struct widget_instance *widget;
	short item;
	boolean profile;

	profile_list_read(FALSE);
	ui_widget_port_host_profile_poll(list);
	item = list_scroll(list, &profile_list.first, (short)(profile_list.count + 1), profile_list_rows());
	if (item != NONE)
		profile_list.chosen = item;
	rows_update(list, profile_list_rows(), profile_row_text);
	profile = profile_list.chosen < profile_list.count;
	text_set(named(description, "player_profile_right_name", 0),
		profile ? profile_list.profiles[profile_list.chosen].player_name : L"");
	visible_set(named(description, "empty_profile_slot_text", 0), !profile);
	visible_set(named(description, "qtr_screen_profile_color_pic", 0), profile);
	visible_set(named(description, "current_level_label", 0), profile);
	visible_set(named(description, "current_level", 0), profile);
	visible_set(named(description, "joystick_controls_label", 0), profile);
	visible_set(named(description, "joystick_controls", 0), profile);
	visible_set(named(description, "skill_level_label", 0), FALSE);
	visible_set(named(description, "skill_level", 0), FALSE);
	if (profile)
	{
		struct player_profile *chosen = &profile_list.profiles[profile_list.chosen];
		short level, difficulty;

		if ((widget = named(description, "qtr_screen_profile_color_pic", 0)) != NULL)
			widget->animation.current_frame_index = (short)PIN(chosen->primary_color_index, 0, COLOR_COUNT - 1);
		if ((widget = named(description, "current_level", 0)) != NULL)
		{
			widget->parameters.text_box.string_list_index =
				(short)PIN(chosen->last_single_player_map_played, 0, NUMBER_OF_SINGLE_PLAYER_LEVELS - 1);
		}
		if ((widget = named(description, "joystick_controls", 0)) != NULL)
			widget->parameters.text_box.string_list_index = chosen->controller_settings.invert_look ? 1 : 0;
		player_profile_get_highest_completed_solo_level(chosen, &level, &difficulty);
		if (level != NONE && (widget = named(description, "skill_level", 0)) != NULL)
		{
			widget->parameters.text_box.string_list_index = difficulty;
			widget->visible = TRUE;
			visible_set(named(description, "skill_level_label", 0), TRUE);
		}
	}
	profile_name_show(description);
}

/* ---------- Controls Setup: the keyboard and mouse's controls
(port/linux/include/halo_keyboard.h), shown a group at a time, two
bindings each */

#define CONTROL_BINDINGS 2
#define CONTROL_ROWS 7
#define CONTROL_NAME_LENGTH 32

static struct
{
	char const *setting;
	wchar_t const *label;
	short group;
} const controls[] =
{
	{ "controls.move_forward", L"MOVE FORWARD", 0 },
	{ "controls.move_backward", L"MOVE BACKWARD", 0 },
	{ "controls.strafe_left", L"STRAFE LEFT", 0 },
	{ "controls.strafe_right", L"STRAFE RIGHT", 0 },
	{ "controls.jump", L"JUMP", 0 },
	{ "controls.crouch", L"CROUCH", 0 },
	{ "controls.fire", L"FIRE", 1 },
	{ "controls.throw_grenade", L"THROW GRENADE", 1 },
	{ "controls.melee", L"MELEE", 1 },
	{ "controls.reload", L"RELOAD", 1 },
	{ "controls.zoom", L"ZOOM", 1 },
	{ "controls.switch_weapon", L"SWITCH WEAPON", 1 },
	{ "controls.switch_grenade", L"SWITCH GRENADE", 1 },
	{ "controls.action", L"ACTION", 2 },
	{ "controls.flashlight", L"FLASHLIGHT", 2 },
	{ "controls.scoreboard", L"SHOW SCORES", 2 },
	{ "controls.pause", L"PAUSE MENU", 2 },
};

static struct
{
	/* PC bindings wait for OK; Xbox bindings save after capture or clear. */
	char bindings[NUMBEROF(controls)][CONTROL_BINDINGS][CONTROL_NAME_LENGTH];
	/* the binding left and right choose, and the one being set */
	short slot;
	short capturing_control;
	short capturing_slot;
	boolean apply_now;
} controls_screen = { { { { 0 } } }, 0, NONE, 0, FALSE };

/* a profile's stable binding code as the name the screen shows ("" for none) */
static void control_binding_name(unsigned short code, char *name, unsigned int size)
{
	int input = halo_input_from_stable(code);

	if (input < 0)
		name[0] = 0;
	else
		halo_input_name(input, name, size);
}

/* "controls screen init" (and "controls screen defaults": the defaults): the bindings of the profile being
edited, or the defaults every profile starts with */
static boolean controls_load(boolean defaults)
{
	struct player_input_profile fresh;
	struct player_input_profile *input = player_ui_get_edit_player_input();
	short control;

	if (defaults || !input)
	{
		player_input_profile_defaults(&fresh);
		input = &fresh;
	}
	for (control = 0; control < NUMBEROF(controls); control++)
	{
		short slot;

		for (slot = 0; slot < CONTROL_BINDINGS; slot++)
			control_binding_name(input->bindings[control][slot], controls_screen.bindings[control][slot],
				CONTROL_NAME_LENGTH);
	}
	controls_screen.capturing_control = NONE;
	return TRUE;
}

/* "controls screen change set" (OK): the screen's bindings into the profile being edited, which is then saved
as every profile setting is (profile_save_now) */
static boolean profile_save_now(void);
static boolean controls_save(void)
{
	struct player_input_profile *input = player_ui_get_edit_player_input();
	short control;
	boolean changed = FALSE;

	if (!input)
		return FALSE;
	for (control = 0; control < NUMBEROF(controls); control++)
	{
		short slot;

		for (slot = 0; slot < CONTROL_BINDINGS; slot++)
		{
			char const *name = controls_screen.bindings[control][slot];
			int runtime = *name ? halo_input_from_name(name) : -1;
			unsigned short code = runtime >= 0 ? halo_input_stable_code(runtime) : PLAYER_INPUT_CODE_NONE;

			if (code != input->bindings[control][slot])
			{
				input->bindings[control][slot] = code;
				changed = TRUE;
			}
		}
	}
	if (changed)
		platform_log("menus: the profile's controls changed");
	return !changed || profile_save_now();
}

static struct widget_instance *control_row(struct widget_instance *widget)
{
	for (; widget; widget = widget->parent)
	{
		if (!strncmp(widget->name, "op_command_", 11))
			return widget;
	}
	return NULL;
}

/* the control on the row (op_command_<n>) in the group shown, else NONE */
static short control_of_row(struct widget_instance *row, short group)
{
	short wanted = row ? (short)(atoi(row->name + 11) - 1) : NONE;
	short control;

	for (control = 0; control < NUMBEROF(controls) && wanted >= 0; control++)
	{
		if (controls[control].group == group && wanted-- == 0)
			return control;
	}
	return NONE;
}

static short controls_group(struct widget_instance *screen)
{
	struct widget_instance *spinner = named(screen, "group_spinner", 0);

	return spinner ? spinner->parameters.list.selected_index : 0;
}

/* "controls begin binding" (A on a row): the next key or button pressed */
static boolean control_capture_begin(struct widget_instance *widget)
{
	short control = control_of_row(control_row(widget), controls_group(screen_of(widget)));

	if (control == NONE)
		return FALSE;
	controls_screen.capturing_control = control;
	controls_screen.capturing_slot = controls_screen.slot;
	platform_binding_capture_begin();
	return TRUE;
}

/* the key or button taken (then bound to no other control), or cleared */
static void control_capture_poll(void)
{
	short control = controls_screen.capturing_control;
	short slot = controls_screen.capturing_slot;
	int input = -1;
	int result;

	if (control == NONE || !(result = platform_binding_capture_poll(&input)))
		return;
	controls_screen.capturing_control = NONE;
	if (result == 1)
	{
		char name[CONTROL_NAME_LENGTH];
		short other, other_slot;

		halo_input_name(input, name, sizeof(name));
		if (!*name)
			return;
		for (other = 0; other < NUMBEROF(controls); other++)
		{
			for (other_slot = 0; other_slot < CONTROL_BINDINGS; other_slot++)
			{
				if (!_stricmp(controls_screen.bindings[other][other_slot], name))
					controls_screen.bindings[other][other_slot][0] = 0;
			}
		}
		snprintf(controls_screen.bindings[control][slot], CONTROL_NAME_LENGTH, "%s", name);
	}
	else if (result == 2)
	{
		controls_screen.bindings[control][slot][0] = 0;
	}
	if (controls_screen.apply_now && (result == 1 || result == 2))
		controls_save();
}

/* "controls update menu": the group's rows, their bindings (the one left
and right choose marked on the row chosen), and the help */
static void controls_update(struct widget_instance *list)
{
	short group = controls_group(list);
	struct widget_instance *row;
	struct widget_instance *focused_row = control_row(list->focused_child);

	control_capture_poll();
	for (row = list->child; row; row = row->next)
	{
		short control = control_of_row(row, group);
		short slot;

		if (strncmp(row->name, "op_command_", 11))
			continue;
		row->visible = control != NONE;
		if (control == NONE)
		{
			if (row == focused_row)
				focus_row(list, 0);
			continue;
		}
		text_set(named(row, "command_label", 0), controls[control].label);
		for (slot = 0; slot < CONTROL_BINDINGS; slot++)
		{
			char const *binding = controls_screen.bindings[control][slot];
			wchar_t text[ROW_TEXT_LENGTH];
			char shown[64];
			short index;

			if (controls_screen.capturing_control == control && controls_screen.capturing_slot == slot)
				snprintf(shown, sizeof(shown), "%s", "PRESS A KEY");
			else if (row == focused_row && controls_screen.slot == slot)
				snprintf(shown, sizeof(shown), "> %s <", *binding ? binding : "-");
			else
				snprintf(shown, sizeof(shown), "%s", *binding ? binding : "-");
			for (index = 0; shown[index] && index < ROW_TEXT_LENGTH - 1; index++)
				text[index] = (wchar_t)(unsigned char)shown[index];
			text[index] = 0;
			text_set(named(row, "command_binding", slot), text);
		}
	}
	if (list->parameters.list.extended_description)
	{
		list->parameters.list.extended_description->parameters.text_box.string_list_index =
			controls_screen.capturing_control != NONE ? 2 : focused_row ? 1 : 0;
	}
}

/* ---------- Multiplayer (port/assets/menus' PLAN: Create Game > Internet
or LAN; Join Game > Server Browser (blank, for now), LAN, Direct Link): the
Xbox's networking, run by the engine's port entry points
(ui_widget_event_handler_functions.c) on our lists */

#define MAXIMUM_ADVERTISED_GAMES 9
#define GAMETYPE_ROWS 10
#define MAXIMUM_GAMETYPES 100
#define LIST_DETAIL_MAXIMUM_ROWS 15
_Static_assert(MENU_LIST_DETAIL_ROWS <= LIST_DETAIL_MAXIMUM_ROWS, "a list-detail window shows more rows than a list holds");
#define TEXT_FIELD_LENGTH 128
#define PLAYLIST_READ_ONLY_BIT 0x40000000UL
/* (a key stroke's modifier, as input_xbox.c has them: shift, control) */
#define KEY_MODIFIER_CONTROL_BIT 1
#define LOBBY_NAME "pc\\xbox\\main_menu\\multiplayer_type_select\\lobby\\lobby_screen"
#define PREVIEW_NAME "pc\\xbox\\main_menu\\multiplayer_type_select\\lobby\\preview_screen"
/* The browser warning uses the same widget history as the other confirm dialogs. */
#define JOIN_BIG_NAME "pc\\xbox\\error\\confirm_join_big_modal_fullscreen"
/* the server browser's password screen (tools/port_settings.py), and the
longest password */
#define PASSWORD_NAME "pc\\xbox\\main_menu\\multiplayer_type_select\\join_game\\password\\password_screen"
/* Direct Link's ENTER CODE screen (a join code or an invite link typed) */
#define CODE_NAME "pc\\xbox\\main_menu\\multiplayer_type_select\\join_game\\code\\code_screen"
/* the server browser's FILTERS screen (tools/port_settings.py): its sort and filters */
#define FILTERS_NAME "pc\\xbox\\main_menu\\multiplayer_type_select\\join_game\\filters\\filters_screen"
/* join by address: the DIRECT IP screen, opened from the server browser's X */
#define DIRECT_IP_NAME "pc\\xbox\\main_menu\\multiplayer_type_select\\direct_ip\\direct_ip_screen"
/* (the letter grid's longest text, so a password typed on a touch screen or a
keyboard can be typed on a controller too) */
#define PASSWORD_LENGTH VIRTUAL_KEYBOARD_FIELD_LENGTH
/* the lobby's panel's lines (the gametype, the players, the countdown, the
invite) */
#define LOBBY_TEXT_LENGTH (ROW_TEXT_LENGTH * 4)
/* Player-visible messages shown from more than one place: one copy each so they cannot drift apart. */
#define HOST_GAME_WAIT_TEXT L"Connected to the host. Waiting for its game..."
#define NETWORK_VERSION_INCOMPATIBLE_FORMAT L"Network version %u is not compatible with this build"
/* The other-version state `debug.direct_link_state` 3 shows without a host (screenshots only). */
#define DIRECT_LINK_STATE_PREVIEW_VERSION 40u

enum
{
	_multiplayer_mode_server_browser,
	_multiplayer_mode_lan,
	_multiplayer_mode_direct_link,
	_multiplayer_mode_host_internet,
	_multiplayer_mode_host_lan,
};

enum
{
	_client_state_searching,
	_client_state_joining,
	_client_state_pregame,
	_client_state_ingame,
	_client_state_postgame,
};

/* a game the client found, as network_client_manager.c has it */
struct advertised_game
{
	byte key_id[8];
	byte key[16];
	/* XNADDR: size, flags, abEnet (the port's machine identifier), ina */
	byte xnaddr[12];
	byte nonce[8];
	unsigned long update_time;
	wchar_t game_name[16];
	long map_version;
	char map_name[0x80];
	short engine_type;
	word machine_count;
	word player_count;
	short maximum_player_count;
	short unknown100;
	short platform;
	boolean open;
	boolean valid;
	boolean has_teams;
	boolean oddball_variant;
};

typedef char verify_advertised_game_platform_offset[offsetof(struct advertised_game, platform) == 0xDE ? 1 : -1];
typedef char verify_advertised_game_open_offset[offsetof(struct advertised_game, open) == 0xE0 ? 1 : -1];

/* the engine's (port) */
short ui_widget_port_multiplayer_maps(char const *const **names, short *last_used);
boolean ui_widget_port_multiplayer_map_choose(short level_index);
boolean ui_widget_port_cooperative_level_choose(char const *map_name, short difficulty);
boolean ui_widget_port_difficulty_next(struct widget_instance *widget, boolean *widget_deleted);
short ui_widget_port_gametypes(long *indices, short maximum, short *last_used);
boolean ui_widget_port_gametype_choose(long profile_index);
boolean ui_widget_port_host(struct widget_instance *widget, struct event_record *event, boolean *widget_deleted);
boolean ui_widget_port_browse(struct widget_instance *widget, struct event_record *event, boolean *widget_deleted);
boolean ui_widget_port_open(struct widget_instance *widget, char const *name, boolean *widget_deleted);
boolean network_game_client_advertised_game_in_progress(void *client, struct advertised_game *game);
boolean network_game_client_advertised_game_dedicated(void *client, struct advertised_game *game);
unsigned int network_game_client_advertised_game_version(void *client, struct advertised_game *game);
unsigned int network_game_client_advertised_game_kind(void *client, struct advertised_game *game);
boolean network_game_client_advertised_game_compatible(void *client, struct advertised_game *game, boolean tell);
boolean network_game_client_advertised_game_needs_enemy_vehicle_entry(void *client, struct advertised_game *game);
boolean ui_widget_port_join(struct widget_instance *widget, void *advertised_game, char const *lobby_name,
	boolean *widget_deleted);
boolean ui_widget_port_multiplayer_player(short controller_index, long profile_index);
boolean ui_widget_port_unjoin_player(struct widget_instance *widget, struct event_record *event,
	boolean *widget_deleted);
void network_game_server_port_set_settings(wchar_t const *name, long maximum_players);
void network_game_server_port_set_cooperative_friendly_fire(short friendly_fire);
void network_game_server_port_set_cooperative_player_collisions(boolean player_collisions);
void network_game_server_port_set_cooperative_ally_friendly_fire(boolean ally_friendly_fire);
void network_game_server_port_set_host_options(boolean follow_camera, boolean team_changes);
void *global_network_game_client_get(void);
void *global_network_game_server_get(void);
boolean network_game_is_splitscreen_local(void);
struct advertised_game *network_game_client_get_available_games(void *client);
boolean network_game_client_advertised_game_is_valid(struct advertised_game *game);
short network_game_client_get_state(void *client, short *state_data);
boolean network_game_client_can_initiate_join(void *client, void *game);
struct network_game *network_game_client_get_game(void *client);
struct network_game *network_game_server_get_game(void *server);
short network_game_client_get_local_machine_index(void);
short network_game_client_get_seconds_to_game_start(void *client);
boolean network_player_is_valid(struct network_player *player);
boolean network_game_client_update_local_player_data(void *client, struct network_player *player);
int halo_menu_pointer_controls(void);
boolean playlist_profile_get(long index, struct game_variant *variant);
boolean playlist_profile_get_display_name(long index, wchar_t *name);
boolean input_get_key(struct key_stroke *key);
boolean game_engine_running(void);
void game_engine_end_game(void);
/* the platform layer's */
int p2p_join_invite(char const *text);
int p2p_invite_link(char *link, int size);
void p2p_set_hosting_allowed(int allowed);
int p2p_peer_address(unsigned char const *identifier, unsigned long *address);
int platform_clipboard_get(char *text, int size);
void platform_clipboard_set(char const *text);
int platform_text_system(void);
void platform_text_field_submit(void);
void platform_text_field(int typing, char const *title, char const *text, int kind);
int platform_text_field_result(char *text, int size);
int config_boolean(char const *name);
int config_variable_string(char const *name, char *text, size_t size);
void ui_widget_port_post_button(short controller_index, short button_index);

/* Match the warning and hosted-game default to the 30 fps hold threshold. Profiles without a full-rate
threshold keep their measured player capacity; with neither, games are not warned about. Joining is never refused. */
static long player_capacity(void)
{
	long full_rate = config_integer("network.full_rate_players");

	return full_rate > 0 ? full_rate : config_integer("network.player_capacity");
}

static boolean player_capacity_exceeded(long players)
{
	long capacity = player_capacity();

	return capacity > 0 && players > capacity;
}

/* a browsed game is marked BIG when its limit exceeds the warning threshold and its player count is already
 * at least half that threshold, so an empty lobby with a large limit is not flagged */
static boolean player_capacity_marked(long players, long maximum_players)
{
	return player_capacity_exceeded(maximum_players) && players * 2 >= player_capacity();
}

static wchar_t const *const engine_names[] = { L"", L"CTF", L"SLAYER", L"ODDBALL", L"KING OF THE HILL", L"RACE" };
static short const maximum_players[] = { 2, 4, 8, 12, 16, 24, 32, 48, 64, 96, 128 };

static struct
{
	short mode;
	/* Create Game's gametype list */
	long gametypes[MAXIMUM_GAMETYPES];
	short gametype_count;
	/* (those of the bank the list's spinner shows: STANDARD, CUSTOM) */
	short bank[MAXIMUM_GAMETYPES], bank_count, bank_shown;
	short gametype_first, gametype_chosen;
	/* the server settings */
	wchar_t game_name[16];
	short maximum_players_index;
	/* (whether it was chosen: until then each game hosted starts within player_capacity()) */
	boolean maximum_players_set;
	/* (co-op's own, so it leaves multiplayer's as it was: each game hosted
	starts with COOPERATIVE_DEFAULT_PLAYERS players at most) */
	short cooperative_maximum_players_index;
	boolean cooperative_maximum_players_set;
	/* the lobby's */
	/* the game under way whose lobby is shown before joining it: its key
	(the client's slot it is in may come to hold another game) */
	byte preview_key_id[8];
	byte preview_xnaddr[12];
	/* its players, as the listing named them (the pre-join lobby is shown only with some) */
	short preview_roster_count;
	struct p2p_roster_player preview_roster[P2P_LISTING_MAXIMUM_ROSTER];
	/* Server Setup's PUBLIC GAME: OFF (each new game starts with
	network.host_public's choice: ON unless set otherwise) */
	boolean game_private;
	/* (Apple builds) an invite was taken: Direct Link says it connects until its game comes */
	boolean invite_pending;
	/* (Apple builds) and opens once the main menu is up (a link that launched the app) */
	boolean invite_jump;
	/* Server Setup's PASSWORD (a public internet game's; empty: none), kept
	while the game runs, never written down */
	char game_password[PASSWORD_LENGTH + 1];
} multiplayer = { .maximum_players_index = NUMBEROF(maximum_players) - 1, .maximum_players_set = FALSE };

/* ---- a text field (Direct Link's link, the game's name): the keyboard
types into it (Ctrl+V pastes), its row's A (enter) is done, B (escape)
cancels */
/* probe-region: text_field_state */
static struct
{
	struct widget_instance *row;
	char text[TEXT_FIELD_LENGTH];
	char before[TEXT_FIELD_LENGTH];
	short maximum;
	void (*done)(char const *text);
	/* a password's: shown as stars (text_field_begin_masked) */
	boolean masked;
} text_field;

/* when the field was last shown, and the menus' functions run since (a
field not shown for a while is let go of: its screen has gone) */
static unsigned long text_field_shown_time;
static int text_field_passes_unshown;
/* probe-region-end: text_field_state */

static boolean text_field_editing(struct widget_instance *row)
{
	return text_field.row && (!row || text_field.row == row);
}

/* a text field is being typed in (ui_widget.c: a bar action's key that is a letter then waits) */
boolean ui_widget_port_text_editing(void)
{
	return text_field_editing(NULL);
}

/* the letter grid's text while it edits the field (controller and mouse: text_field_start), and the field's caption */
/* probe-region: text_field_grid_state */
static boolean text_field_grid;
static wchar_t text_field_wide[VIRTUAL_KEYBOARD_FIELD_LENGTH + 1];
/* (when the field's text was longer than the grid holds: the length the grid
was given, so DONE on that text unedited keeps the whole of it) */
static size_t text_field_grid_cut;
static wchar_t text_field_caption_text[64];
/* probe-region-end: text_field_grid_state */

/* the field's caption: the first text its menu file gives its row or the row's widgets (the row's label), its
closing colon dropped; empty for a row with none */
static wchar_t const *text_field_caption_find(struct widget_instance const *widget)
{
	for (; widget; widget = widget->next)
	{
		wchar_t const *text = pc_menu_widget_text(widget->definition_tag_index);
		if (text && text[0])
			return text;
		if ((text = text_field_caption_find(widget->child)) != NULL)
			return text;
	}
	return NULL;
}

static wchar_t const *text_field_caption(struct widget_instance const *row)
{
	wchar_t const *text = !row ? NULL : pc_menu_widget_text(row->definition_tag_index);
	size_t length = 0;

	if (row && (!text || !text[0]))
		text = text_field_caption_find(row->child);
	for (; text && text[length] && length < NUMBEROF(text_field_caption_text) - 1; length++)
		text_field_caption_text[length] = text[length];
	while (length && (text_field_caption_text[length - 1] == L':' || text_field_caption_text[length - 1] == L' '))
		length--;
	text_field_caption_text[length] = 0;
	return text_field_caption_text;
}

/* the caption as the system's dialog's title (an Apple TV's): its ASCII letters */
static char const *text_field_title(struct widget_instance const *row)
{
	static char title[NUMBEROF(text_field_caption_text)];
	wchar_t const *caption = text_field_caption(row);
	size_t length;

	for (length = 0; caption[length] && length < sizeof(title) - 1; length++)
		title[length] = caption[length] >= L' ' && caption[length] <= L'~' ? (char)caption[length] : '?';
	title[length] = 0;
	return title;
}

static void text_field_finish(boolean advance);
static void text_field_end(boolean keep);
static void text_field_insert(char const *text);

/* the letter grid's DONE: its text becomes the field's, which finishes as Return does */
static void text_field_grid_saved(wchar_t const *text)
{
	char narrow[TEXT_FIELD_LENGTH];
	size_t length;

	if (!text_field_grid || !text_field.row)
		return;
	text_field_grid = FALSE;
	for (length = 0; text[length] && length < sizeof(narrow) - 1; length++)
		narrow[length] = text[length] >= L' ' && text[length] <= L'~' ? (char)text[length] : '?';
	narrow[length] = 0;
	/* (a cut copy left as it was never replaces the whole text) */
	if (!(text_field_grid_cut && length == text_field_grid_cut && !memcmp(narrow, text_field.text, length)))
	{
		text_field.text[0] = 0;
		text_field_insert(narrow);
	}
	text_field_finish(TRUE);
}

/* the letter grid backed out of: the field's text is as it was */
static void text_field_grid_canceled(void)
{
	if (!text_field_grid)
		return;
	text_field_grid = FALSE;
	if (text_field.row)
		text_field_end(FALSE);
}

static void text_field_start(struct widget_instance *row, char const *text, short maximum,
	void (*done)(char const *text), short kind)
{
	struct key_stroke key;

	if (text_field.row)
		text_field_end(FALSE);
	text_field.row = row;
	focus_chain(row);

	snprintf(text_field.text, sizeof(text_field.text), "%s", text);
	snprintf(text_field.before, sizeof(text_field.before), "%s", text);
	text_field.maximum = (short)MIN(maximum, TEXT_FIELD_LENGTH - 1);
	text_field.done = done;
	text_field.masked = kind == HALO_TEXT_FIELD_PASSWORD;
	text_field_shown_time = system_milliseconds();
	text_field_passes_unshown = 0;
	while (input_get_key(&key))
		;
	/* the platform's own text entry where it has one (touch's keyboard, a
	hardware keyboard, an Apple TV's dialog); the letter grid on controller
	and mouse */
	if (platform_text_system())
	{
		platform_text_field(TRUE, text_field_title(row), text_field.text, kind);
		return;
	}
	{
		size_t count = MIN((size_t)text_field.maximum + 1, NUMBEROF(text_field_wide));
		size_t length;

		for (length = 0; text_field.text[length] && length < count - 1; length++)
			text_field_wide[length] = (wchar_t)(unsigned char)text_field.text[length];
		text_field_wide[length] = 0;
		text_field_grid_cut = text_field.text[length] ? length : 0;
		text_field_grid = TRUE;
		/* (no grid to edit with: the field closes as it was, not left open
		with nothing to type into it) */
		if (!virtual_keyboard_launch_field(text_field_wide, (word)(count * sizeof(wchar_t)), text_field_caption(row),
			text_field_grid_saved, text_field_grid_canceled))
		{
			text_field_grid = FALSE;
			text_field_end(FALSE);
		}
	}
}

static void text_field_begin(struct widget_instance *row, char const *text, short maximum,
	void (*done)(char const *text))
{
	text_field_start(row, text, maximum, done, HALO_TEXT_FIELD_PLAIN);
}

/* a number's field: as text_field_begin, the system keyboard open on its digits */
static void text_field_begin_number(struct widget_instance *row, char const *text, short maximum,
	void (*done)(char const *text))
{
	text_field_start(row, text, maximum, done, HALO_TEXT_FIELD_NUMBER);
}

/* a password's field: as text_field_begin, its text shown as stars */
static void text_field_begin_masked(struct widget_instance *row, char const *text, short maximum,
	void (*done)(char const *text))
{
	text_field_start(row, text, maximum, done, HALO_TEXT_FIELD_PASSWORD);
}

static void text_field_end(boolean keep)
{
	void (*done)(char const *text) = text_field.done;

	/* (the flag goes first: closing the grid cancels it, which would end the field again) */
	if (text_field_grid)
	{
		text_field_grid = FALSE;
		if (virtual_keyboard_active())
			virtual_keyboard_close();
	}
	platform_text_field(FALSE, NULL, NULL, FALSE);
	text_field.row = NULL;
	text_field.done = NULL;
	if (!keep)
		snprintf(text_field.text, sizeof(text_field.text), "%s", text_field.before);
	else if (done)
		done(text_field.text);
}

static void text_field_insert(char const *text)
{
	size_t length = strlen(text_field.text);

	for (; *text && length < (size_t)text_field.maximum; text++)
	{
		if (*text >= ' ' && *text <= '~')
			text_field.text[length++] = *text;
	}
	text_field.text[length] = 0;
}

/* Done returns to the action; Return advances through the editable fields first. */
static void text_field_finish(boolean advance)
{
	struct widget_instance *row = text_field.row;
	struct widget_instance *screen = screen_of(row);
	struct widget_instance *action = named(screen, "button_ok", 0);
	if (!action) action = named(screen, "op_start_game", 0);
	if (!action) action = named(screen, "direct_ip_button_join", 0);
	if (advance && row)
	{
		struct widget_instance *next = NULL;
		if (!strcmp(row->name, "op_server_address"))
		{
			next = named(screen, "op_server_port", 0);
		}
		if (!strcmp(row->name, "op_server_name")) next = named(screen, "op_password", 0);
		if (next && next->visible) action = next;
	}
	text_field_end(TRUE);
	focus_chain(action);
}

/* Read the typed characters and show a caret while editing. */
static void text_field_show(struct widget_instance *value, char const *text, boolean editing)
{
	wchar_t shown[TEXT_FIELD_LENGTH + 2];
	short index;
	boolean concealed = editing && text_field.masked;

	if (editing)
	{
		text_field_shown_time = system_milliseconds();
		text_field_passes_unshown = 0;
		struct key_stroke key;
		char asked[TEXT_FIELD_LENGTH];

		/* the system's dialog's text (an Apple TV's), whole: Done also
		presses Start, which the field's row takes as Enter; Cancel stops
		the editing, and the row's A asks again */
		int result = platform_text_field_result(asked, sizeof(asked));
		switch (result)
		{
		case 1:
			text_field.text[0] = 0;
			text_field_insert(asked);
			break;
		case 3:
		case 4:
			text_field.text[0] = 0;
			text_field_insert(asked);
			text_field_finish(result == 4);
			if (result == 4) platform_text_field_submit();
			editing = FALSE;
			text = text_field.text;
			break;
		case 2:
			text_field_end(FALSE);
			text_set(value, L"");
			return;
		}
		while (editing && input_get_key(&key))
		{
			size_t length = strlen(text_field.text);

			if (key.key_code == _key_backspace)
			{
				if (length)
					text_field.text[length - 1] = 0;
			}
			else if (TEST_FLAG(key.modifier_flags, KEY_MODIFIER_CONTROL_BIT) && key.key_code == _key_v)
			{
				char clipboard[TEXT_FIELD_LENGTH];

				if (platform_clipboard_get(clipboard, sizeof(clipboard)))
					text_field_insert(clipboard);
			}
			else if ((unsigned char)key.ascii_code >= ' ' && (unsigned char)key.ascii_code <= '~')
			{
				char character[2] = { key.ascii_code, 0 };

				text_field_insert(character);
			}
		}
		text = text_field.text;
	}
	for (index = 0; text[index] && index < TEXT_FIELD_LENGTH; index++)
		shown[index] = concealed ? L'*' : (wchar_t)(unsigned char)text[index];
	if (editing && (system_milliseconds() / 500) % 2)
		shown[index++] = L'_';
	shown[index] = 0;
	text_set(value, shown);
	/* Keep the field being edited visible while filtering other text. */
	if (editing && value)
		text_filter_exempt(value->parameters.text_box.text);
	else if (!text_field_editing(NULL))
		text_filter_exempt(NULL);
}

/* ---- the menu */

#ifdef HALO_IOS
/* (Apple builds; network_test.c's host too) an internet screen is opened
(Create Game > Internet, Join Game > Server Browser or Direct Link): with
internet play off, the player is asked once whether to turn it on, where
network.online_ask says the question is owed (halo_internet.h). Asked at
the next pump, so the screen opens first, and what it shows follows the
answer */
void menu_internet_screen_opened(void)
{
	if (!halo_internet_should_ask(config_boolean("network.online"), p2p_running(),
		config_boolean("network.online_ask"), menu_in_network_game()))
	{
		return;
	}
	platform_log("menus: an internet screen opened with internet play off; asking");
	platform_internet_play_request();
}
#endif

/* The multiplayer type screen's SPLIT SCREEN row on an iPhone with no game controller connected for the second
player: drawn gray, still focusable so its panel says why, and doing nothing when chosen. Every other device (an
iPad has touch split screen) and every phone with a controller connected plays as before. */
boolean menu_split_screen_needs_controller(void)
{
#ifdef HALO_IOS
	if (!host_sdl_is_phone())
		return FALSE;
	/* SDL lists keyboards and key devices as gamepads, so ask GameController for real pads */
	if (host_gamepad_physical_count() > 0)
		return FALSE;
	return TRUE;
#else
	return FALSE;
#endif
}

/* ---------- rows that wait on a device or a setting (menu_live_rows.h; <child shown_when= disabled_when=>, a patch
<row disabled_when=> and <disable>) */

/* the conditions on the child reference a row is made from, and those of every row of a list (ui_widget.c: the
references are its own) */
unsigned long ui_widget_port_row_flags(struct widget_instance const *row);
short ui_widget_port_list_row_flags(struct widget_instance const *list, unsigned long *flags, short maximum);
short pc_menu_patch_row_alternate_description(long list_tag, long row_tag);
boolean pc_menu_patch_list_index(long list_tag, long row_tag, short *description);
#define LIVE_ROWS_MAXIMUM 64

/* whether a game controller is connected: GameController's real pads on an Apple device (not a keyboard or the touch
overlay), always on the other ports, where no row waits on one */
boolean menu_controller_connected(void)
{
#ifdef HALO_IOS
	return host_gamepad_physical_count() > 0;
#else
	return TRUE;
#endif
}

/* whether the kind of device a row is shown for (its shown_when flag) is there now: a touch screen (an iPhone or an
iPad), a keyboard, or no game controller. Asked every frame, so the row follows a device that comes or goes. */
static boolean live_shown(unsigned long flags)
{
	extern int platform_menu_keyboard(void);

	if ((flags & MENU_SHOWN_NO_CONTROLLER) && menu_controller_connected())
		return FALSE;
	if ((flags & MENU_SHOWN_KEYBOARD) && !platform_menu_keyboard())
		return FALSE;
	if (flags & MENU_SHOWN_TOUCH)
	{
#if defined(HALO_IOS)
		if (halo_host_flag("HALO_HOST_TVOS") || halo_host_visionos() || halo_host_flag("HALO_HOST_MAC"))
			return FALSE;
#elif !defined(HALO_ANDROID)
		return FALSE;
#endif
	}
	return TRUE;
}

/* whether a row is one its shown_when hides now (ui_widget.c counts it among the rows the list's descriptions are
numbered by, so the numbers do not move with the devices) */
boolean ui_widget_port_row_shown_when_hidden(struct widget_instance const *row)
{
	unsigned long flags = ui_widget_port_row_flags(row);

	return (flags & MENU_SHOWN_MASK) && !live_shown(flags);
}

/* every column list, every frame (ui_widget.c): each row with a shown_when is shown by it, and the focus leaves a row
that went (to the shown row before it, else the first shown). A list with no such row is left as it is. */
void ui_widget_port_live_rows(struct widget_instance *list)
{
	struct widget_instance *row, *target;
	unsigned long flags[LIVE_ROWS_MAXIMUM];
	short index = 0, count = ui_widget_port_list_row_flags(list, flags, LIVE_ROWS_MAXIMUM);
	boolean any = FALSE;

	for (row = list->child; row && index < count; row = row->next, index++)
	{
		if (flags[index] & MENU_SHOWN_MASK)
		{
			row->visible = live_shown(flags[index]);
			any = TRUE;
		}
	}
	if (!any || !list->focused_child || list->focused_child->visible)
		return;
	for (target = list->focused_child->previous; target && !target->visible; target = target->previous)
		;
	for (row = list->child; !target && row; row = row->next)
	{
		if (row->visible)
			target = row;
	}
	/* (within the list alone: the screen's focus may be on another of its lists) */
	if (target)
		focus_child(list, target);
}

/* a row that is gray, still focusable so its panel says why, and does nothing when chosen, while the condition its
child reference names holds (disabled_when): INTERNET with internet play off in Settings, SPLIT SCREEN on an iPhone
with no controller for a second player. The conditions are the flags' alone: no row is found by its name. */
static boolean menu_row_disabled(struct widget_instance const *widget)
{
	unsigned long flags = ui_widget_port_row_flags(widget);

	if (!(flags & MENU_DISABLED_MASK))
		return FALSE;
	return (flags & MENU_DISABLED_UNKNOWN) ||
		((flags & MENU_DISABLED_NO_CONTROLLER) && !menu_controller_connected()) ||
		((flags & MENU_DISABLED_INTERNET_OFF) && !config_boolean("network.online")) ||
		((flags & MENU_DISABLED_SPLIT_NEEDS_PAD) && menu_split_screen_needs_controller());
}

/* the number of the description (panel text and picture) a list's chosen row is shown by, given its own: a row its
condition disables shows its alternate. One rule for every list: a list a patch changed names the alternate row
(alternate=, whose number the patch keeps when that row is removed again), and a list the generator writes holds the
alternates after the rows' own, one for each disabled_when row in the rows' order. A row with no alternate keeps its
own (ui_widget.c also checks the number against the description's strings). */
short menu_row_disabled_description(struct widget_instance *list, short own)
{
	struct widget_instance *row;
	unsigned long flags[LIVE_ROWS_MAXIMUM];
	short rows, index = 0, ordinal = 0, alternate, unused;

	if (!list->focused_child || !menu_row_disabled(list->focused_child))
		return own;
	alternate = pc_menu_patch_row_alternate_description(list->definition_tag_index,
		list->focused_child->definition_tag_index);
	if (alternate != NONE)
		return alternate;
	if (pc_menu_patch_list_index(list->definition_tag_index, NONE, &unused))
		return own;
	rows = ui_widget_port_list_row_flags(list, flags, LIVE_ROWS_MAXIMUM);
	for (row = list->child; row && row != list->focused_child && index < rows; row = row->next, index++)
	{
		if (flags[index] & MENU_DISABLED_MASK)
			ordinal++;
	}
	return (short)(rows + ordinal);
}

/* Whether an activation (A, which mouse clicks and taps arrive as, or the custom activation) lands on a disabled
row: the grayed INTERNET and SPLIT SCREEN rows, whether the handler sits on the row or on a screen or list above it
(the row in focus is found down the focused children). The menus then refuse the press with the error sound
(ui_widget.c) and run no handler, so no screen opens. Focus is not an activation: the panel text still shows. */
boolean ui_widget_port_disabled_row_activation(struct widget_instance const *widget, short event_type)
{
	if (event_type != BUTTON_A && event_type != EVENT_CUSTOM_ACTIVATION)
		return FALSE;
	for (; widget; widget = widget->focused_child)
	{
		if (menu_row_disabled(widget))
			return TRUE;
	}
	return FALSE;
}

/* the mode a multiplayer type item (by its name) chooses */
static short multiplayer_mode_named(char const *name)
{
	/* (an instance's name is cut to 31 characters:
	"multiplayer_type_create_interne") */
	return
		strstr(name, "create_inter") ? _multiplayer_mode_host_internet :
		strstr(name, "create_lan") ? _multiplayer_mode_host_lan :
		strstr(name, "join_lan") ? _multiplayer_mode_lan :
		strstr(name, "join_direct") ? _multiplayer_mode_direct_link : _multiplayer_mode_server_browser;
}

/* probe-region: invite_return */
/* what an invite changed when Direct Link opened over another screen (invite_jump): Back from Direct Link goes
back to that screen, whose flow (co-op's setup, a game being hosted, the list of games) goes on as it was */
static struct
{
	boolean active;
	short mode;
	short player_spawn_count;
	short controllers[MAXIMUM_LOCAL_PLAYERS];
} invite_return;

/* (Back; before the screen under Direct Link opens again, whose own events have the last word) */
static void invite_return_restore(void)
{
	short player;

	if (!invite_return.active)
		return;
	invite_return.active = FALSE;
	multiplayer.mode = invite_return.mode;
	player_spawn_count = invite_return.player_spawn_count;
	player_ui_reset_single_player_local_player_controllers();
	for (player = 0; player < MAXIMUM_LOCAL_PLAYERS; player++)
	{
		if (invite_return.controllers[player] != NONE)
			player_ui_set_single_player_local_player_controller(player, invite_return.controllers[player]);
	}
}

/* the main menu, which every flow left or played out comes back to (main_menu_initialize): the interrupted one is over.
Not when Direct Link joins: its lobby's Back is Direct Link again */
void menu_invite_return_forget(void)
{
	invite_return.active = FALSE;
}

/* probe-region-end: invite_return */

/* a mode chosen, by an item's name or by an action that says it outright */
static void multiplayer_mode_apply(short mode)
{
	/* (a new flow) */
	menu_invite_return_forget();
	multiplayer.mode = mode;
	multiplayer.invite_pending = FALSE;
#ifdef HALO_IOS
	if (multiplayer.mode == _multiplayer_mode_host_internet || multiplayer.mode == _multiplayer_mode_direct_link ||
		multiplayer.mode == _multiplayer_mode_server_browser)
	{
		menu_internet_screen_opened();
	}
#endif
}

/* "mp type set mode": the item's (by its name) */
static void multiplayer_mode_set(struct widget_instance *widget)
{
	multiplayer_mode_apply(multiplayer_mode_named(widget->name));
}

#ifdef HALO_IOS
/* the main menu's build number (ui_widget_game_data_input_functions.c): this app's version */
void pc_menu_version_text(char *text, long size)
{
	char version[64];

	host_sdl_app_version(version, sizeof(version));
	snprintf(text, size, "VISR %s", version);
}
#endif

/* player 1's profile for the controller's player in a network game */
static boolean multiplayer_player(short controller)
{
	struct player_profile profile;

	if (!campaign_profile(controller, &profile))
		return campaign_fail();
	return ui_widget_port_multiplayer_player(controller, player_ui_get_active_player_profile_index(0));
}

#define HOST_PROFILE_NAME "ui\\shell\\main_menu\\player_profiles_select\\solo_game_player_profile_select_screen"
#define HOST_MAP_SELECT_NAME "ui\\shell\\main_menu\\multiplayer_type_select\\connected\\connected_map_select_wrapper"

/* Create Game with no profile (a fresh install): the game's own profile
picker (the one the campaign opens, with its new-profile card) asks for one
first, and the controller that pressed it hosts. Hosting goes on to the map
once the profile exists (host_profile_poll, from the picker's list update),
before the picker's own next step (the campaign's levels) can be chosen */
static struct
{
	short controller;
	boolean visited;
} host_profile = { NONE, FALSE };

/* the profile screen's list opened: the first open is the host's own. The list
opens again after the name keyboard and the saving screen, so later opens do
not end the host's turn; host_profile_continue does, once the profile exists */
void ui_widget_port_host_profile_visit(void);
void ui_widget_port_host_profile_visit(void)
{
	if (host_profile.controller != NONE)
		host_profile.visited = TRUE;
}

/* the server made, once player 1 is in: an internet one (an invite, Discord)
or a LAN one */
static boolean multiplayer_host_start(struct widget_instance *widget, struct event_record *event,
	boolean *widget_deleted)
{
	p2p_set_hosting_allowed(multiplayer.mode == _multiplayer_mode_host_internet);
	/* (in the server browser, if Server Setup's PUBLIC GAME is ON, which a
	new game starts with as network.host_public says) */
	multiplayer.game_private = !config_boolean("network.host_public");
	p2p_set_hosting_public(multiplayer.mode == _multiplayer_mode_host_internet && !multiplayer.game_private);
	multiplayer.cooperative_maximum_players_set = FALSE;
	return ui_widget_port_host(widget, event, widget_deleted);
}

/* Create Game's ("join controller to mp game", first): player 1 in, and
the server made. With no profile, the profile screen opens instead, and its
choice goes on to the map (the browser's second handler, "mp type set mode",
does not run once a screen has opened) */
enum host_outcome
{
	_host_refused,			/* nothing was made, and it said so (internet off, no player) */
	_host_server_failed,	/* the server did not start (the game's port is in use, by another copy of the game) */
	_host_asked_for_profile,	/* the profile screen is open, and host_profile_continue goes on from there */
	_host_server_made		/* the server is made and player 1 is in */
};

static boolean multiplayer_host_mode(struct widget_instance *widget, struct event_record *event, short controller,
	boolean *widget_deleted, short mode, boolean off, enum host_outcome *outcome)
{
	struct player_profile profile;

	*outcome = _host_refused;
	if (off)
		return campaign_fail();
	multiplayer_mode_apply(mode);
	if (!campaign_profile(controller, &profile))
	{
		host_profile.controller = controller;
		host_profile.visited = FALSE;
		*outcome = _host_asked_for_profile;
		return ui_widget_port_open(widget, HOST_PROFILE_NAME, widget_deleted);
	}
	if (!multiplayer_player(controller))
		return FALSE;
	if (!multiplayer_host_start(widget, event, widget_deleted))
	{
		*outcome = _host_server_failed;
		return FALSE;
	}
	*outcome = _host_server_made;
	return TRUE;
}

/* the server did not start: said once, as the Create Game item's second handler ("mp type set mode") said it (a
failed handler function plays no sound of its own) */
static boolean host_failed(void)
{
	platform_log("menus: the game could not be made (is its port in use?)");
	return campaign_fail();
}

static boolean multiplayer_host(struct widget_instance *widget, struct event_record *event, short controller,
	boolean *widget_deleted)
{
	enum host_outcome outcome;

	return multiplayer_host_mode(widget, event, controller, widget_deleted, multiplayer_mode_named(widget->name),
		menu_row_disabled(widget), &outcome);
}

/* hosting goes on to the map: the server is made and player 1 is in */
static boolean host_map_open(struct widget_instance *widget, boolean *widget_deleted)
{
	*widget_deleted = FALSE;
	return ui_widget_port_open(widget, HOST_MAP_SELECT_NAME, widget_deleted);
}

/* the server browser's CREATE: an Internet game, said outright (the bar's action is not an item named for its mode,
so the mode cannot come from the widget that ran it) */
static boolean browser_create(struct widget_instance *widget, struct event_record *event, short controller,
	boolean *widget_deleted)
{
	enum host_outcome outcome;

	if (!multiplayer_host_mode(widget, event, controller, widget_deleted,
		_multiplayer_mode_host_internet, !config_boolean("network.online"), &outcome))
	{
		return outcome == _host_server_failed ? host_failed() : FALSE;
	}
	/* with no profile the profile screen is open and host_profile_continue goes on to the map; otherwise the server
	is made and the map is next, which the Create Game item's second handler ("mp type set mode") opens and a bar
	action, which has one handler, cannot */
	if (outcome != _host_server_made)
		return TRUE;
	return host_map_open(widget, widget_deleted);
}

/* the profile just made is player 1's: hosting goes on to the map */
static boolean host_profile_continue(struct widget_instance *widget, struct event_record *event,
	boolean *widget_deleted)
{
	struct player_profile profile;
	short controller = host_profile.controller;

	host_profile.controller = NONE;
	if (controller == NONE || !campaign_profile(controller, &profile) || !multiplayer_player(controller))
		return campaign_fail();
	if (!multiplayer_host_start(widget, event, widget_deleted))
		return host_failed();
	return host_map_open(widget, widget_deleted);
}

/* (from ui_widget.c's text-box render) SYSTEM LINK PLAY's empty-list message when the
platform knows why no game can appear: Local Network access off, or discovery that reaches
only other Apple devices. NULL keeps the disc's "looking for games" message. */
wchar_t const *ui_widget_port_lan_empty_text(void)
{
#ifdef HALO_IOS
	switch (halo_lan_empty_text(posix_lan_status()))
	{
	case HALO_LAN_TEXT_REFUSED:
		return L"Local network access is off for VISR in\r\nSettings > Privacy & Security > Local Network.";
	case HALO_LAN_TEXT_APPLE_ONLY:
		return L"Looking for games from other iPhones, iPads, and Vision Pros on your Wi-Fi network.\r\nFor other systems, use an invite link.";
	}
#endif
	return NULL;
}

/* (from the profile list's update) once the profile screen's New Player
Profile made one (the game's own name keyboard and saving screens ran), the
host goes on */
void ui_widget_port_host_profile_poll(struct widget_instance *list)
{
	struct player_profile profile;
	struct event_record event;
	boolean deleted = FALSE;

	if (host_profile.controller == NONE || !host_profile.visited || virtual_keyboard_active() ||
		!campaign_profile(host_profile.controller, &profile))
	{
		return;
	}
	memset(&event, 0, sizeof(event));
	event.controller_index = host_profile.controller;
	host_profile_continue(list, &event, &deleted);
}

/* ---- the map list (the Map screen's): its chip row's SINGLEPLAYER levels,
MULTIPLAYER maps, CUSTOM SINGLEPLAYER or CUSTOM MULTIPLAYER maps (above). It
opens from several places, its entry (halo_ui_map_tabs.h; spec 2026-12-06
select map everywhere), which decides the tabs offered and the step after a
map: a multiplayer map goes on to the gametypes (split screen's on split
screen); a level or Custom Edition campaign map goes on to the game's own SELECT DIFFICULTY screen, whose
declared next step (difficulty_next) is Server Setup for a hosted network co-op game, or starting the campaign
alone (LOAD LEVEL's level cards and CUSTOM CAMPAIGN card). */


static struct
{
	short kind;
	/* the multiplayer maps (ui_widget_port_multiplayer_maps): the Xbox's,
	then the Custom Edition ones */
	short map_count;
	short first, chosen;
	/* the generated Map screen's list, whose maps are a strip of tiles (NULL on the disc's own map screens); the
	strip's scroll and the pointer's hold on it (halo_ui_grid.h); the map each placed tile shows */
	struct widget_instance *grid_list;
	struct halo_ui_grid_strip strip;
	/* where this visit opened from, and for a host's pick between rounds whether the hosted game is co-op */
	enum halo_map_tabs_entry entry;
	boolean hosted_campaign;
} map_list;

/* probe-region: map entry */
/* The entry of the visit an open of ours is making (ui_widget_port_map_list_open), NONE outside one. It is set only
for the length of the open: the screen's created handlers, the list's among them, run inside the load
(widget_instance_initialize), so the entry goes with its own visit and a failed open leaves nothing for the next. */
static int map_list_opening = NONE;

/* (ui_widget.c's loaders between rounds, LOAD LEVEL's CUSTOM CAMPAIGN card) open the Map screen as an entry: from a
widget of the screen being left (ui_widget_port_open), or with none as a screen of its own */
boolean ui_widget_port_map_list_open(int entry, char const *name, struct widget_instance *opener,
	boolean *widget_deleted)
{
	boolean opened;

	map_list_opening = PIN(entry, HALO_MAP_TABS_HOST, HALO_MAP_TABS_CUSTOM_CAMPAIGN);
	opened = opener ? ui_widget_port_open(opener, name, widget_deleted) :
		ui_widget_load_by_name_or_tag(name, NONE, NULL, NONE, NONE, NONE, NONE) != NULL;
	map_list_opening = NONE;
	return opened;
}

/* The game's own buttons open the Map screen through its disc wrappers (a host's CREATE, split screen's pregame and
postgame); menu_equivalence.h names each wrapper's entry and pc_menu_screen_open (menu_tags.c) declares it here as the
wrapper loads. An open of ours that already passed an entry keeps it. ui_widget_load_by_name_or_tag saves the entry
before a load and restores it after, so a declared entry lasts for its own load only. */
void ui_widget_port_map_list_declare(int entry)
{
	if (map_list_opening == NONE)
		map_list_opening = PIN(entry, HALO_MAP_TABS_HOST, HALO_MAP_TABS_CUSTOM_CAMPAIGN);
}

int ui_widget_port_map_list_entry_save(void)
{
	return map_list_opening;
}

void ui_widget_port_map_list_entry_restore(int entry)
{
	map_list_opening = entry;
}

/* the entry of a visit starting now: the one its opener passed or declared. Never read from ambient state (whether a
split screen game is set up): the flow that opened the screen names it. An undeclared open is a host's CREATE. */
static enum halo_map_tabs_entry map_list_entry_now(void)
{
	if (map_list_opening != NONE)
		return (enum halo_map_tabs_entry)map_list_opening;
	return HALO_MAP_TABS_HOST;
}
/* probe-region-end: map entry */

static boolean hosting_cooperative(void);

/* ---- LOAD LEVEL's CUSTOM CAMPAIGN card (halo_ui_map_tabs.h): the game's level list counts it, draws it with our
caption and words, and opens the Map screen's custom campaign entry on A */
#define MAP_SCREEN_NAME "pc\\xbox\\main_menu\\multiplayer_type_select\\connected\\connected_map_select_wrapper"
#define LOAD_LEVEL_CARD_STRINGS_NAME "pc\\xbox\\main_menu\\solo_level_select\\custom_campaign_card"

/* (ui_widget_event_handler_functions.c) LOAD LEVEL's cards: the levels, then the card when custom campaign maps are
installed */
short ui_widget_port_load_level_cards(void)
{
	return (short)halo_load_level_cards(custom_edition_maps_count(TRUE));
}

/* (ui_widget_event_handler_functions.c) whether LOAD LEVEL's card at this index is CUSTOM CAMPAIGN */
boolean ui_widget_port_load_level_card_is_custom(short card)
{
	return halo_load_level_card_is_custom(card, custom_edition_maps_count(TRUE));
}

/* (ui_widget_event_handler_functions.c) A on LOAD LEVEL's card *card of *cards. A level's is the game's own: NONE. On
the card the custom maps are looked at again: with its maps still there it opens the Map screen on CAMPAIGN and CUSTOM
alone (TRUE); with them gone since the list opened, the card hides and the selection falls back to the first level
(*cards and *card as they are now, halo_load_level_settle; FALSE). */
int ui_widget_port_load_level_card_choose(struct widget_instance *list, short *card, short *cards,
	boolean *widget_deleted)
{
	int selected = *card;

	difficulty_next_reset();
	if (*card < HALO_LOAD_LEVEL_LEVELS)
		return NONE;
	custom_edition_maps_look_again();
	*cards = (short)halo_load_level_settle(&selected, custom_edition_maps_count(TRUE));
	if (selected != *card)
	{
		*card = (short)selected;
		ui_play_audio_feedback_sound(SOUND_ERROR);
		return FALSE;
	}
	ui_widget_port_map_list_open(HALO_MAP_TABS_CUSTOM_CAMPAIGN, MAP_SCREEN_NAME, list, widget_deleted);
	return TRUE;
}

/* (ui_widget.c) the card's caption (0) and words (1), from the generated string list */
wchar_t const *ui_widget_port_load_level_card_string(short index)
{
	long tag_index = tag_loaded('ustr', LOAD_LEVEL_CARD_STRINGS_NAME);

	return tag_index != NONE ? unicode_string_list_get_string(tag_index, index) : NULL;
}

/* (the Map screen's chip row: below, with the chip rows it is one of) */
static struct widget_instance *map_tabs_row(struct widget_instance *list);
static short map_tabs_update(struct widget_instance *list, struct widget_instance *row);
static void map_tabs_start(struct widget_instance *list, char const *const *names, short last_used);
static void map_tabs_restart(short last_used);
static void map_tabs_map_chosen(short kind, short entry);
static boolean map_list_up_out(struct widget_instance *list);
static void map_list_focus_off_empty(struct widget_instance *list);
static struct widget_instance *chip_row_above(struct widget_instance *screen, struct widget_instance *below);

#define SERVER_SETUP_NAME "pc\\xbox\\main_menu\\multiplayer_type_select\\server_settings\\server_settings_screen"

static short map_entry_count(void)
{
	return map_kind_count(map_list.kind, map_list.map_count);
}

static void map_level_text(short level, wchar_t *text);

/* ---- the Map screen's tile strip (the generated screen's; the disc's own map screens keep their cards): the
kind's maps as picture tiles in rows that scroll sideways a column at a time (halo_ui_grid.h; the numbers are
tools/menu_geometry.py's). The strip is one child of the list, under the screen's chip row; its tiles are placed here
each frame, and the list's d-pad handlers and the screen's pointer rules below move among them. */

/* (ui_widget.c: a map picture widget set to a map's picture by halo_ui_map_art.h's rule; the art shown) */
int ui_widget_port_map_picture_set(struct widget_instance *picture, short display_index);

/* probe-region: map art */
/* a tile's parts for its art (halo_ui_map_art.h): a map's picture, its own or the unknown-map picture, with its name
over a shade; a map whose pictures cannot be drawn, its name in an outlined box; an empty slot, the empty-slot picture
alone. Only a map is an item: an empty slot is disabled, which keeps the focus, the buttons and the legend's SELECT
off it. */
static void map_tile_show(struct widget_instance *tile, enum halo_ui_map_art art, wchar_t const *name)
{
	boolean picture = art == HALO_UI_MAP_ART_PICTURE || art == HALO_UI_MAP_ART_UNKNOWN_MAP;
	struct widget_instance *empty = named(tile, "map_grid_empty", 0);

	tile->disabled = !halo_ui_map_art_is_item(art);
	visible_set(named(tile, "map_grid_picture", 0), picture);
	visible_set(named(tile, "map_grid_name", 0), picture);
	visible_set(named(tile, "map_grid_shade", 0), picture);
	visible_set(named(tile, "map_grid_no_art", 0), art == HALO_UI_MAP_ART_BARE);
	visible_set(empty, art == HALO_UI_MAP_ART_EMPTY_SLOT);
	if (empty)
		empty->animation.current_frame_index = MENU_MAP_EMPTY_SLOT_FRAME;
	text_set(named(tile, "map_grid_name", 0), name);
	text_set(named(tile, "map_grid_no_art_name", 0), name);
}
/* probe-region-end: map art */

static struct widget_instance *map_grid(struct widget_instance *list)
{
	return named(list, "map_grid", 0);
}

/* whether the focus is above the strip, on the chip row (anywhere but the list) */
static boolean map_grid_row_focused(struct widget_instance *list)
{
	return list->parent && list->parent->focused_child != list;
}

/* the strip takes the list's focus (the tile chosen draws it) */
static void map_grid_focus_list(struct widget_instance *list)
{
	/* (the whole chain: a hover or a tap may come while another part of the screen holds the focus) */
	if (map_grid(list))
		focus_chain(map_grid(list));
}

/* the strip glides to where the map chosen is whole */
static void map_grid_reveal(void)
{
	struct halo_ui_grid shape = halo_ui_map_grid_for(map_entry_count());

	halo_ui_grid_strip_reveal(&shape, &map_list.strip, map_list.chosen, map_entry_count());
}

static void map_grid_entry_text(short entry, wchar_t *text)
{
	switch (map_list.kind)
	{
	case MAP_KIND_SINGLEPLAYER: map_level_text(entry, text); break;
	case MAP_KIND_MULTIPLAYER: multiplayer_map_text(entry, text); break;
	case MAP_KIND_CUSTOM_SINGLEPLAYER: custom_campaign_map_text(entry, text); break;
	default: custom_multiplayer_map_text(entry, text); break;
	}
}

static short map_grid_display_index(short entry)
{
	/* (a campaign level's picture is looked up as the multiplayer maps' are) */
	return map_list.kind == MAP_KIND_SINGLEPLAYER ?
		custom_edition_maps_display_index(main_get_solo_level_name(entry)) :
		map_kind_display_index(map_list.kind, entry);
}

/* probe-region: map words */
/* A map's description for the line under the strip, from the words its own screen shows. The disc's descriptions are
broken into short lines for a narrow card, some inside a word ("Cove-" over "nant"): here the first paragraph (up to
a blank line) is flowed into one line for the text box to wrap in its own width. A line break is a space; a break
after a hyphen that split a word (a small letter follows) puts the word back together, and one after a hyphen of a
compound ("Hydro-" over "Processing") keeps the hyphen. A line that only states player counts is left out: the facts
line has them. */
#define MAP_WORDS_LENGTH 192

/* Whether a trimmed description line [begin, end) states a custom map's player counts: eight or more characters,
a digit first, " players" inside ("2-8 players"). English only: a description in another language is not recognized,
and its counts line then stays in the words. One place for both the facts line and the words line. */
static boolean map_description_line_is_player_counts(wchar_t const *begin, wchar_t const *end)
{
	static wchar_t const players[] = L" players";
	wchar_t const *at;

	if (end - begin < 8 || begin[0] < '0' || begin[0] > '9')
		return FALSE;
	for (at = begin; at + 8 <= end; at++)
		if (!ustrncmp(at, players, 8))
			return TRUE;
	return FALSE;
}

static void map_words_flow(wchar_t const *string, wchar_t *text, short capacity)
{
	short length = 0;

	while (string && *string)
	{
		wchar_t const *end = string, *last;
		boolean counts = FALSE;

		while (*end && *end != '\r' && *end != '\n')
			end++;
		for (last = end; last > string && last[-1] == ' '; last--)
			;
		while (string < last && *string == ' ')
			string++;
		counts = map_description_line_is_player_counts(string, last);
		if (string == last && length)
			break;
		if (string < last && !counts)
		{
			if (length && text[length - 1] == '-' && length >= 2 && text[length - 2] != ' ')
			{
				if (*string >= 'a' && *string <= 'z')
					length--;
			}
			else if (length && length < capacity - 1)
				text[length++] = ' ';
			for (; string < last && length < capacity - 1; string++)
				text[length++] = *string;
		}
		/* (one line break: "\r\n", or either alone) */
		string = end;
		if (*string == '\r')
			string++;
		if (*string == '\n')
			string++;
	}
	text[length] = 0;
}

/* a string of the disc's list, or of our list of the same strings when the map in use has no such list; NULL past
the list's end (a string list too short answers with a built-in string, text_group.c) */
static wchar_t const *map_words_string(char const *disc_list, char const *our_list, short index)
{
	long tag_index = tag_loaded('ustr', disc_list);
	struct string_list *strings;

	if (tag_index == NONE)
		tag_index = tag_loaded('ustr', our_list);
	strings = tag_index != NONE ? unicode_string_list_definition_get(tag_index) : NULL;
	if (!strings || index < 0 || index >= strings->strings.count)
		return NULL;

	return unicode_string_list_get_string(tag_index, index);
}

/* The description of a map of a kind, "" when it has none. A campaign level's is the text LOAD LEVEL's card shows,
read from the card's own string list (MAP_WORDS_CAMPAIGN_LIST is the list of the card's description widget); a
multiplayer map's is the first lines of the disc's map screen text; a custom map's, campaign or multiplayer, is its
own description file's (the <name>.txt beside the map, its author's words), and a custom map without one has its
facts line alone. Nothing here is written for a map. */
#define MAP_WORDS_CAMPAIGN_LIST "ui\\shell\\main_menu\\solo_level_select\\map_data"
#define MAP_WORDS_CAMPAIGN_OUR_LIST "pc\\xbox\\main_menu\\solo_level_select\\map_data"
#define MAP_WORDS_MULTIPLAYER_LIST "ui\\shell\\main_menu\\multiplayer_type_select\\mp_map_select\\map_data"
#define MAP_WORDS_MULTIPLAYER_OUR_LIST "pc\\xbox\\main_menu\\multiplayer_type_select\\mp_map_select\\map_data"

static void map_words(int kind, short entry, short display, wchar_t *text, short capacity)
{
	wchar_t const *string = NULL;

	switch (kind)
	{
	case MAP_KIND_SINGLEPLAYER:
		string = map_words_string(MAP_WORDS_CAMPAIGN_LIST, MAP_WORDS_CAMPAIGN_OUR_LIST, entry);
		break;
	case MAP_KIND_MULTIPLAYER:
		string = map_words_string(MAP_WORDS_MULTIPLAYER_LIST, MAP_WORDS_MULTIPLAYER_OUR_LIST, display);
		break;
	case MAP_KIND_CUSTOM_SINGLEPLAYER:
	case MAP_KIND_CUSTOM_MULTIPLAYER:
		string = custom_edition_maps_own_description(display);
		break;
	default:
		break;
	}
	map_words_flow(string, text, capacity);
}
/* probe-region-end: map words */

/* a map's player counts ("2-8 players"), where it states them: never the rest of its description */
static void map_grid_player_counts(short display, wchar_t *text)
{
	wchar_t const *description, *line;
	short length;

	text[0] = 0;
	if (map_list.kind == MAP_KIND_MULTIPLAYER)
	{
		string_get("pc\\xbox\\main_menu\\multiplayer_type_select\\mp_map_select\\player_counts", display, text);
		return;
	}
	description = custom_edition_maps_description(display);
	for (line = description; line && *line; )
	{
		wchar_t const *end = line;

		while (*end && *end != '\r' && *end != '\n')
			end++;
		if (map_description_line_is_player_counts(line, end))
		{
			length = (short)MIN(end - line, ROW_TEXT_LENGTH - 1);
			ustrncpy(text, line, length);
			text[length] = 0;
			return;
		}
		while (*end == '\r' || *end == '\n')
			end++;
		line = end;
	}
}

/* under the strip: the name of the map chosen, then whether it is a stock or a custom map and its player counts,
then its description (map_words) */
static void map_grid_info_update(struct widget_instance *list, short count)
{
	struct widget_instance *name_line = named(list, "map_grid_info_name", 0);
	struct widget_instance *facts_line = named(list, "map_grid_info_facts", 0);
	struct widget_instance *words_line = named(list, "map_grid_info_words", 0);
	wchar_t name[ROW_TEXT_LENGTH], counts[ROW_TEXT_LENGTH], facts[ROW_TEXT_LENGTH], words[MAP_WORDS_LENGTH];
	boolean custom = map_list.kind == MAP_KIND_CUSTOM_SINGLEPLAYER || map_list.kind == MAP_KIND_CUSTOM_MULTIPLAYER;
	short length, index;

	visible_set(name_line, TRUE);
	visible_set(facts_line, count > 0);
	visible_set(words_line, count > 0);
	if (count <= 0)
	{
		/* (a kind with no maps says so where a map's name would be) */
		string_get("pc\\xbox\\main_menu\\multiplayer_type_select\\mp_map_select\\map_grid_empty",
			custom ? 1 : 0, name);
		text_set(name_line, name);
		return;
	}
	map_grid_entry_text(map_list.chosen, name);
	map_grid_player_counts(map_grid_display_index(map_list.chosen), counts);
	/* (a built-in map's line is its player counts alone; a custom map's says it is one first) */
	facts[0] = 0;
	if (custom)
		string_get("pc\\xbox\\main_menu\\multiplayer_type_select\\mp_map_select\\map_grid_kinds", 0, facts);
	length = (short)ustrlen(facts);
	if (counts[0] && length < ROW_TEXT_LENGTH - 4)
	{
		if (length)
		{
			facts[length++] = ' ';
			facts[length++] = 0x00B7;
			facts[length++] = ' ';
		}
		for (index = 0; counts[index] && length < ROW_TEXT_LENGTH - 1; index++)
			facts[length++] = counts[index];
	}
	facts[length] = 0;
	text_set(name_line, name);
	text_set(facts_line, facts);
	/* (the description follows the map chosen, as the name does; with no facts line it takes that line's place) */
	map_words(map_list.kind, map_list.chosen, map_grid_display_index(map_list.chosen), words, MAP_WORDS_LENGTH);
	text_set_length(words_line, words, MAP_WORDS_LENGTH);
	if (words_line)
		words_line->vertical_offset = (short)(facts[0] ? 0 : -MENU_MAP_GRID_INFO_WORDS_RISE);
}

/* the strip's tile of a slot in a shape (enum halo_menu_map_tile), or with slot HALO_MENU_MAP_TILE_FOCUS the shape's
focus outline: found by its role (map_tile=), NULL if the strip has none */
static struct widget_instance *map_grid_tile(struct widget_instance *grid, int shape, int slot)
{
	struct widget_instance *child;

	for (child = grid ? grid->child : NULL; child; child = child->next)
	{
		struct halo_menu_meta const *meta = pc_menu_meta(child->definition_tag_index);

		if (meta->map_tile == shape && meta->map_tile_slot == slot)
			return child;
	}
	return NULL;
}

/* each frame: the strip moved on, and its tiles given the maps now in view */
static void map_grid_update(struct widget_instance *list, short count)
{
	struct halo_ui_grid shape = halo_ui_map_grid_for(count);
	/* (a short list has its own set of wider tiles and their outline: the other set stays hidden) */
	int tile_shape = halo_ui_map_grid_is_wide(count) ? HALO_MENU_MAP_TILE_WIDE : HALO_MENU_MAP_TILE_NARROW;
	short slots = (short)(tile_shape == HALO_MENU_MAP_TILE_WIDE ? MENU_MAP_GRID_WIDE_SLOTS : MENU_MAP_GRID_SLOTS);
	struct widget_instance *grid = map_grid(list), *child;
	struct widget_instance *outline = map_grid_tile(grid, tile_shape, HALO_MENU_MAP_TILE_FOCUS);
	int begin, end, tiles;
	short slot;

	visible_set(grid, TRUE);
	for (child = grid->child; child; child = child->next)
	{
		int shape = pc_menu_meta(child->definition_tag_index)->map_tile;

		if (shape != HALO_MENU_MAP_TILE_NONE && shape != tile_shape)
			visible_set(child, FALSE);
	}
	for (child = list->child; child; child = child->next)
	{
		if (ui_widget_port_list_row(child))
			child->visible = FALSE;
	}
	/* (a strip the pointer moved takes the focus along once it is at rest) */
	map_list.chosen = (short)halo_ui_grid_strip_step(&shape, &map_list.strip,
		MIN(MAX(main_get_seconds_elapsed(), 0.0f), 0.1f), map_list.chosen, count);
	map_grid_info_update(list, count);
	grid->focused_child = NULL;
	visible_set(outline, FALSE);
	/* (a full page of tiles at least: those past the kind's maps are placeholders) */
	tiles = halo_ui_grid_tiles(&shape, count);
	halo_ui_grid_visible_columns(&shape, map_list.strip.drag.offset, tiles, &begin, &end);
	for (slot = 0; slot < slots; slot++)
	{
		short entry = (short)(begin * shape.rows + slot);
		struct widget_instance *tile, *picture;
		struct halo_ui_grid_rect rect;
		wchar_t text[ROW_TEXT_LENGTH];
		enum halo_ui_map_art art;

		tile = map_grid_tile(grid, tile_shape, slot);
		visible_set(tile, FALSE);
		if (!tile || entry >= end * shape.rows || entry >= tiles)
			continue;
		rect = halo_ui_grid_tile_rect(&shape, entry, map_list.strip.drag.offset);
		tile->horizontal_offset = (short)roundf(rect.x);
		tile->vertical_offset = (short)roundf(rect.y);
		tile->visible = TRUE;
		picture = named(tile, "map_grid_picture", 0);
		/* (a slot past the kind's maps pads the page: an empty slot, no item) */
		text[0] = 0;
		if (halo_ui_grid_placeholder(entry, count))
			art = HALO_UI_MAP_ART_EMPTY_SLOT;
		else
		{
			art = picture ? (enum halo_ui_map_art)ui_widget_port_map_picture_set(picture, map_grid_display_index(entry)) :
				HALO_UI_MAP_ART_BARE;
			map_grid_entry_text(entry, text);
		}
		map_tile_show(tile, art, text);
		if (!halo_ui_map_art_is_item(art))
			continue;
		/* (the strip always has a focused tile, the one chosen while it is in view and else the first shown, so
		the list's events have somewhere to go; the outline draws only while the strip holds the list's focus) */
		if (entry == map_list.chosen || !grid->focused_child)
			focus_child(grid, tile);
		if (entry == map_list.chosen && !map_grid_row_focused(list))
		{
			/* (the one focus rule, by the list's kind of item: a tile is a card, which a finger does not outline) */
			if (outline && ui_widget_list_draws_focus(list, TRUE))
			{
				outline->horizontal_offset = tile->horizontal_offset;
				outline->vertical_offset = tile->vertical_offset;
				outline->visible = TRUE;
			}
		}
	}
}

/* "port map grid left", "right", "up" and "down": the list's own d-pad, in the place of a column list's tabbing.
Among the tiles a step is halo_ui_grid_move's, and up from the top row is the chip row. The difficulty step's numbered
rows go up and down, and up from the first is the chip row too. */
static boolean map_grid_direction(struct widget_instance *list, int dx, int dy)
{
	short count = map_entry_count();
	struct halo_ui_grid shape = halo_ui_map_grid_for(count);

	if (!map_grid(list))
		return FALSE;
	if ((dy < 0 && halo_ui_grid_up_leaves(&shape, map_list.chosen, count)) || !halo_ui_grid_holds_focus(count))
	{
		if (!map_list_up_out(list))
			map_list_focus_off_empty(list);
		return TRUE;
	}
	map_list.chosen = (short)halo_ui_grid_move(&shape, map_list.chosen, count, dx, dy);
	map_grid_focus_list(list);
	map_grid_reveal();
	return TRUE;
}

static boolean widget_within(struct widget_instance *root, struct widget_instance *widget)
{
	struct widget_instance *child;

	if (root == widget)
		return TRUE;
	for (child = root ? root->child : NULL; child; child = child->next)
	{
		if (widget_within(child, widget))
			return TRUE;
	}
	return FALSE;
}

/* A join that is ready presses its JOIN row: joining replaces widgets only in event dispatch, so the row takes the
focus and a synthetic A goes to the controller that asked to join (one a local player holds; else player one's) */
static void join_press_post(struct widget_instance *row, short controller)
{
	if (row)
		focus_chain(row);
	ui_widget_port_post_button(controller >= 0 && controller < 4 ? controller : 0, BUTTON_A);
}


/* (ui_widget.c, before the lists' and buttons' pointer rules) the Map screen's strip under a finger or a mouse:
halo_ui_grid_pointer's rules, with the map it says to focus or to open (A, as the d-pad's) taken here. Nonzero
when the strip took the pointer. */
int ui_widget_port_screen_pointer(struct widget_instance *root, struct halo_ui_pointer *pointer, float dt)
{
	struct halo_ui_grid shape = halo_ui_map_grid_for(map_entry_count());
	struct widget_instance *list = map_list.grid_list;
	struct halo_ui_grid_input input;
	struct halo_ui_grid_result result;

	/* (the list is looked for, never read, until it is found under the screen in front) */
	if (!list || !widget_within(root, list) || !map_grid(list))
	{
		map_list.strip.captured = map_list.strip.was_held = 0;
		return 0;
	}
	input = (struct halo_ui_grid_input){ pointer->x, pointer->y, pointer->click_x, pointer->click_y,
		pointer->held, pointer->left_clicks, pointer->moved, pointer->wheel_steps, pointer->radius > 0,
		pointer->back_swipes, halo_ui_drag_slop(pointer->radius), dt };
	result = halo_ui_grid_pointer(&shape, &map_list.strip, &input, map_entry_count(),
		list->focused_child == map_grid(list) ? map_list.chosen : NONE);
	/* (the host turns a finger's drag into wheel steps for the lists: the strip has its own drag) */
	if (result.taken || pointer->radius > 0)
		pointer->wheel_steps = 0;
	if (!result.taken)
		return 0;
	pointer->left_clicks = pointer->moved = 0;
	if (result.open != NONE || result.focus != NONE)
	{
		map_list.chosen = (short)(result.open != NONE ? result.open : result.focus);
		map_grid_focus_list(list);
	}
	if (result.open != NONE)
		join_press_post(NULL, 0); /* (the one synthetic A: the strip's own row is already focused) */
	if (result.open != NONE || result.focus != NONE || result.stepped)
		halo_ui_pointer_feedback(result.open != NONE ? 2 : 1);
	return 1;
}

/* the strip shown now, if it is this one: the generated Map screen's. */
static boolean map_grid_is_shown(struct widget_instance *strip)
{
	return strip && map_list.grid_list && strip == map_grid(map_list.grid_list);
}

/* (ui_widget.c) the strip's large arrows, the carousel's: each shows while the strip can step a column that way
(halo_ui_grid_can_step), outside the columns in view (halo_ui_grid_arrow_x) */
boolean ui_widget_port_strip_arrow_x(struct widget_instance *strip, int side, float width, float limit_x0,
	float limit_x1, float *x)
{
	short count = map_entry_count();
	struct halo_ui_grid shape = halo_ui_map_grid_for(count);

	if (!map_grid_is_shown(strip))
		return FALSE;
	if (!halo_ui_grid_can_step(&shape, side, map_list.strip.drag.offset, count))
		return FALSE;
	*x = halo_ui_grid_arrow_x(&shape, side, map_list.strip.drag.offset, halo_ui_grid_tiles(&shape, count), width,
		HALO_UI_STRIP_ARROW_GAP, limit_x0, limit_x1);
	return TRUE;
}

short *ui_widget_port_strip_arrow_flash(struct widget_instance *strip)
{
	return map_grid_is_shown(strip) ? &map_list.strip.arrow_flash : NULL;
}

/* a click on a large arrow: the strip goes a column that way, as a tap on a peek does, the focus following */
void ui_widget_port_strip_step(struct widget_instance *strip, int side)
{
	struct halo_ui_grid shape = halo_ui_map_grid_for(map_entry_count());

	if (map_grid_is_shown(strip) && halo_ui_grid_holds_focus(map_entry_count()))
		halo_ui_grid_strip_step_toward(&shape, &map_list.strip, side, map_entry_count());
}

/* opens the maps at the entry given */
static void map_open(struct widget_instance *list, short entry)
{
	short count;

	count = map_entry_count();
	map_list.chosen = (short)PIN(entry, 0, MAX(count - 1, 0));
	if (map_grid(list))
	{
		struct halo_ui_grid shape = halo_ui_map_grid_for(count);

		halo_ui_grid_strip_reset(&shape, &map_list.strip, map_list.chosen, count);
		map_grid_focus_list(list);
	}
	else
	{
		map_list.first = map_rows_first(map_list.chosen, count);
		map_rows_focus(list, map_list.first, map_list.chosen);
	}
}

static void map_level_text(short level, wchar_t *text)
{
	string_get("pc\\xbox\\main_menu\\map_list", level, text);
}

/* "mp level list initialize": on the multiplayer map used last */
static boolean map_list_initialize(struct widget_instance *list)
{
	char const *const *names;
	short last_used = 0;

	difficulty_next_reset();
	/* (the entry, once a visit: the one its open passed or its disc wrapper declared, else a host's CREATE) */
	map_list.entry = map_list_entry_now();
	map_list.hosted_campaign = hosting_cooperative();
	/* (the maps folders looked for again as the list opens) */
	custom_edition_maps_look_again();
	map_list.map_count = ui_widget_port_multiplayer_maps(&names, &last_used);
	/* (a Custom Edition map's kind, when it was one) */
	map_list.kind = MAP_KIND_MULTIPLAYER;
	if (last_used >= xbox_multiplayer_map_count(map_list.map_count))
	{
		map_list.kind = MAP_KIND_CUSTOM_MULTIPLAYER;
		last_used -= xbox_multiplayer_map_count(map_list.map_count);
	}
	map_list.grid_list = map_grid(list) ? list : NULL;
	map_open(list, last_used);
	/* (the chip row starts on its first update: it is the screen's child after the list, so it does not exist yet
	while the list is being made) */
	map_tabs_restart((short)(last_used + (map_list.kind == MAP_KIND_CUSTOM_MULTIPLAYER ?
		xbox_multiplayer_map_count(map_list.map_count) : 0)));
	return TRUE;
}

/* "mp map list update": the chip row's kind, the step's rows, and beside
them the level or map chosen: its picture, name and words */
static void map_list_update(struct widget_instance *list)
{
	struct widget_instance *description = list->parameters.list.extended_description;
	struct widget_instance *tabs = map_tabs_row(list);
	short kind = tabs ? map_tabs_update(list, tabs) : map_list.kind, count, entry;
	short shown;

	if (kind != map_list.kind)
	{
		boolean above = map_grid_row_focused(list);

		map_list.kind = kind;
		map_open(list, 0);
		if (map_grid(list) && above)
			map_list_up_out(list);
	}
	count = map_entry_count();
	if (map_grid(list))
	{
		/* (a strip with no maps cannot hold the focus, however the kind came to change: the chip row takes it) */
		if (!halo_ui_grid_holds_focus(count) && !map_grid_row_focused(list))
			map_list_focus_off_empty(list);
		map_grid_update(list, count);
		/* (the panel's backdrop is the screen's, beside the list: it goes with the panel) */
		visible_set(named(list->parent, "sel_list_desc_bkd", 0), FALSE);
		/* (the tiles are the pictures, and the lines under the strip the words: no panel) */
		visible_set(named(description, "mp_map_right_item", 0), FALSE);
		return;
	}
	entry = map_rows_update(list, &map_list.first, count, kind == MAP_KIND_SINGLEPLAYER ? map_level_text :
		kind == MAP_KIND_MULTIPLAYER ? multiplayer_map_text :
		kind == MAP_KIND_CUSTOM_SINGLEPLAYER ? custom_campaign_map_text : custom_multiplayer_map_text);
	if (entry != NONE)
		map_list.chosen = entry;
	visible_set(named(description, "mp_map_right_item", 0), map_list.chosen < count);
	shown = map_list.chosen;
	if (kind == MAP_KIND_SINGLEPLAYER)
	{
		map_description_show(description, shown, NONE);
		level_description(description, "replay_level", shown);
	}
	else
	{
		map_description_show(description, NONE,
			map_list.chosen < count ? map_kind_display_index(kind, shown) : NONE);
	}
	profile_name_show(description);
}

/* probe-region: map choose */
#define DIFFICULTY_SCREEN_NAME "ui\\shell\\main_menu\\difficulty_select\\difficulty_select_list_screen"
#define SPLIT_SCREEN_GAMETYPES_NAME "ui\\shell\\main_menu\\multiplayer_type_select\\split_screen\\gametype_select_screen_wrapper"

/* "mp level select" (the list's OK): the map chosen, or a level's
difficulties, or the level at the difficulty chosen; the step after it is
the entry's. FALSE stays on the Map screen (the host's gametypes open on
TRUE). */
static boolean map_list_choose(struct widget_instance *list, short controller, boolean *widget_deleted)
{
	short chosen = map_list.chosen;

	if (chosen >= map_entry_count())
		return campaign_fail();
	if (map_tabs_row(list))
		map_tabs_map_chosen(map_list.kind, chosen);
	/* (a multiplayer map: the Xbox's, then the Custom Edition ones, in the
	multiplayer maps; split screen's goes on to its own gametypes) */
	if (map_list.kind == MAP_KIND_MULTIPLAYER || map_list.kind == MAP_KIND_CUSTOM_MULTIPLAYER)
	{
		if (!ui_widget_port_multiplayer_map_choose((short)(chosen + (map_list.kind == MAP_KIND_CUSTOM_MULTIPLAYER ?
			xbox_multiplayer_map_count(map_list.map_count) : 0))))
			return FALSE;
		if (map_list.entry == HALO_MAP_TABS_SPLIT_SCREEN)
			return ui_widget_port_open(list, SPLIT_SCREEN_GAMETYPES_NAME, widget_deleted);
		return TRUE;
	}
	ui_play_audio_feedback_sound(SOUND_FORWARD);
	/* LOAD LEVEL's custom campaign: the map is the game's, and the difficulty is asked by the game's own SELECT
	DIFFICULTY screen (the one LOAD LEVEL opens after a level), which starts it alone */
	if (map_list.entry == HALO_MAP_TABS_CUSTOM_CAMPAIGN)
	{
		struct player_profile profile;
		char const *map_name = custom_map_level_name(map_list.kind, chosen);

		if (!map_name || !campaign_profile(controller, &profile))
			return campaign_fail();
		difficulty_next_reset();
		campaign_select_map(map_name, controller);
		return ui_widget_port_open(list, DIFFICULTY_SCREEN_NAME, widget_deleted);
	}
	/* a hosted co-op game: the game's own SELECT DIFFICULTY screen, which then sets the game up and goes on to
	Server Setup (the gametypes' place) */
	{
		char const *map_name = map_list.kind == MAP_KIND_SINGLEPLAYER ? main_get_solo_level_name(chosen) :
			custom_map_level_name(map_list.kind, chosen);

		if (!map_name)
			return campaign_fail();
		strncpy(difficulty_next.map_name, map_name, sizeof(difficulty_next.map_name) - 1);
		difficulty_next.map_name[sizeof(difficulty_next.map_name) - 1] = 0;
		difficulty_next.next = DIFFICULTY_NEXT_SERVER_SETUP;
		return ui_widget_port_open(list, DIFFICULTY_SCREEN_NAME, widget_deleted);
	}
}

/* the game's SELECT DIFFICULTY screen's start (its list's OK, with the difficulty chosen): the declared next step
when it is Server Setup, the co-op game set up and Server Setup opened (TRUE); FALSE leaves it to start the
campaign alone, which only a flow that declared nothing (a solo one) reaches. A co-op game that cannot be set up
starts nothing: the standard dialog says so and the screen goes back to the map list, so no later press on it
can fall through to the solo start with the solo level */
boolean ui_widget_port_difficulty_next(struct widget_instance *widget, boolean *widget_deleted)
{
	if (difficulty_next.next != DIFFICULTY_NEXT_SERVER_SETUP)
		return FALSE;
	if (!ui_widget_port_cooperative_level_choose(difficulty_next.map_name, main_get_difficulty()))
	{
		difficulty_next_reset();
		campaign_fail();
		display_error_text_deferred(L"The co-op game could not be set up.", NONE);
		ui_widget_port_go_back(widget);
		*widget_deleted = TRUE;
		return TRUE;
	}
	/* the step stays declared: BACK from Server Setup is this screen again, still the host's. Every way into and out of
	the flow (the map list's opening and back, LOAD LEVEL, a new campaign) resets it */
	ui_widget_port_open(widget, SERVER_SETUP_NAME, widget_deleted);
	return TRUE;
}
/* probe-region-end: map choose */

/* "port map list back" (B on the list): out of the Map screen */
static boolean map_list_back(struct widget_instance *list, boolean *widget_deleted)
{
	ui_play_audio_feedback_sound(SOUND_BACK);
	difficulty_next_reset();
	ui_widget_port_go_back(list);
	*widget_deleted = TRUE;
	return TRUE;
}

/* (the gametype editor's: Server Setup's copy of the game's gametype) */
static void gametype_setup_begin(void);
static void gametype_setup_end(void);
static boolean gametype_setup_apply(void);
static void gametype_setup_type(wchar_t *text);

/* ---- the gametype list: its spinner's bank (STANDARD: the built-in ones,
CUSTOM: those saved) in its first row, then the bank's gametypes */

static void gametype_bank_read(short bank)
{
	short index;

	multiplayer.bank_shown = bank;
	multiplayer.bank_count = 0;
	for (index = 0; index < multiplayer.gametype_count; index++)
	{
		boolean standard = ((unsigned long)multiplayer.gametypes[index] & PLAYLIST_READ_ONLY_BIT) != 0;

		if (standard == (bank == 0))
			multiplayer.bank[multiplayer.bank_count++] = index;
	}
	multiplayer.gametype_first = 0;
	multiplayer.gametype_chosen = 0;
}

/* "mp profiles list initialize": on the gametype used last */
static boolean gametype_list_initialize(struct widget_instance *list)
{
	short last, index;

	multiplayer.gametype_count = ui_widget_port_gametypes(multiplayer.gametypes, MAXIMUM_GAMETYPES, &last);
	gametype_bank_read(multiplayer.gametype_count && !((unsigned long)multiplayer.gametypes[last] &
		PLAYLIST_READ_ONLY_BIT) ? 1 : 0);
	for (index = 0; index < multiplayer.bank_count; index++)
	{
		if (multiplayer.bank[index] == last)
			multiplayer.gametype_chosen = index;
	}
	multiplayer.gametype_first = (short)PIN(multiplayer.gametype_chosen - GAMETYPE_ROWS / 2, 0,
		MAX(0, multiplayer.bank_count - GAMETYPE_ROWS));
	focus_row(list, (short)(1 + multiplayer.gametype_chosen - multiplayer.gametype_first));
	return TRUE;
}

/* a gametype's name, in a row's text (the name's own buffer is longer:
playlist_profile_get_display_name fills MAX_GAMENAME characters) */
static void gametype_display_name(long profile_index, wchar_t *text)
{
	wchar_t name[MAX_GAMENAME];

	text[0] = 0;
	if (playlist_profile_get_display_name(profile_index, name))
	{
		ustrncpy(text, name, ROW_TEXT_LENGTH - 1);
		text[ROW_TEXT_LENGTH - 1] = 0;
	}
}

static void gametype_name(short item, wchar_t *text)
{
	text[0] = 0;
	if (item >= 0 && item < multiplayer.bank_count)
		gametype_display_name(multiplayer.gametypes[multiplayer.bank[item]], text);
}

/* "gt select list update": the bank shown, its rows (from the second), and
the gametype chosen: its name, picture and rules */
static void gametype_list_update(struct widget_instance *list)
{
	struct widget_instance *description = list->parameters.list.extended_description;
	struct widget_instance *row;
	struct widget_instance *widget;
	short row_index = 0, focused = NONE, count;

	count = (short)MIN(multiplayer.bank_count, GAMETYPE_ROWS);
	/* (the rows after the spinner's: scrolled as list_scroll does) */
	for (row = list->child; row; row = row->next, row_index++)
	{
		if (row == list->focused_child && row_index >= 1 && row_index <= GAMETYPE_ROWS)
			focused = (short)(row_index - 1);
	}
	if (focused == count - 1 && multiplayer.gametype_first + count < multiplayer.bank_count)
	{
		multiplayer.gametype_first++;
		focus_row(list, (short)focused);
		focused--;
	}
	else if (focused == 0 && multiplayer.gametype_first > 0)
	{
		multiplayer.gametype_first--;
		focus_row(list, 2);
		focused++;
	}
	if (focused != NONE)
		multiplayer.gametype_chosen = (short)(multiplayer.gametype_first + focused);
	for (row = list->child, row_index = 0; row; row = row->next, row_index++)
	{
		wchar_t text[ROW_TEXT_LENGTH];

		if (row_index < 1 || row_index > GAMETYPE_ROWS)
			continue;
		row->visible = row_index - 1 < count;
		gametype_name((short)(multiplayer.gametype_first + row_index - 1), text);
		text_set(named(row, "list_item_text", 0), text);
		if (named(row, "list_item_arrows", 0))
			named(row, "list_item_arrows", 0)->visible = row == list->focused_child;
		if (named(row, "scroll_up_button", 0))
			named(row, "scroll_up_button", 0)->visible = FALSE;
		if (named(row, "scroll_down_button", 0))
			named(row, "scroll_down_button", 0)->visible = FALSE;
	}
	visible_set(named(description, "locked_gametype_icon", 0), FALSE);
	visible_set(named(description, "gametype_right_item", 0), multiplayer.bank_count > 0);
	if (multiplayer.gametype_chosen < multiplayer.bank_count)
	{
		struct game_variant variant;
		wchar_t text[ROW_TEXT_LENGTH * 2];

		gametype_name(multiplayer.gametype_chosen, text);
		text_set(named(description, "gametype_right_name", 0), text);
		if (playlist_profile_get(multiplayer.gametypes[multiplayer.bank[multiplayer.gametype_chosen]], &variant))
		{
			long engine = PIN(variant.game_engine_index, 0, 5);

			if ((widget = named(description, "gametype_right_pic", 0)) != NULL)
				widget->animation.current_frame_index = menu_gametype_picture_frame(engine);
			usnprintf(text, NUMBEROF(text) - 1, L"%s\r\n%s\r\nScore to win: %ld", engine_names[engine],
				variant.universal_variant.teams ? L"Teams" : L"Free for all", variant.universal_variant.score_to_win);
			text[NUMBEROF(text) - 1] = 0;
			text_set(named(description, "gametype_right_data", 0), text);
		}
	}
	profile_name_show(description);
}

/* "mp profile set for game" */
static boolean gametype_choose(void)
{
	gametype_setup_end();
	if (multiplayer.gametype_chosen >= multiplayer.bank_count)
		return campaign_fail();
	return ui_widget_port_gametype_choose(multiplayer.gametypes[multiplayer.bank[multiplayer.gametype_chosen]]);
}

/* ---- the server settings */

static void game_name_done(char const *text)
{
	short index;

	for (index = 0; text[index] && index < NUMBEROF(multiplayer.game_name) - 1; index++)
		multiplayer.game_name[index] = (wchar_t)(unsigned char)text[index];
	multiplayer.game_name[index] = 0;
}

/* Whether a network game is co-op: a campaign level or a Custom Edition
campaign map, with no game engine (set up by
ui_widget_port_cooperative_level_choose). A Custom Edition map this machine
has not is taken to be one: co-op is the only game with no game engine. */
static boolean game_cooperative(struct network_game const *game)
{
	return game && !game->variant.game_engine_index &&
		(custom_edition_maps_level_campaign(game->map.name) ||
		(custom_edition_level_name(game->map.name) && custom_edition_maps_display_index(game->map.name) == NONE));
}

/* the same, for the game this machine is hosting */
static boolean hosting_cooperative(void)
{
	void *server = global_network_game_server_get();

	/* (debug.menu_open_coop: Server Setup as a co-op host's, with no server) */
	if (config_boolean("debug.menu_open_coop"))
		return TRUE;
	return server && game_cooperative(network_game_server_get_game(server));
}

/* Server Setup's gametype rows, which co-op hides */
static char const *const server_settings_gametype_rows[] =
{
	"op_game_type", "op_gametype_options",
};

/* the most players a co-op game hosted starts with (maximum_players') */
#define COOPERATIVE_DEFAULT_PLAYERS 16
/* Shared help indices stay stable when rows are merged (port_settings.py). */
#define COOPERATIVE_FRIENDLY_FIRE_HELP 32
#define COOPERATIVE_EXTRA_ENEMIES_HELP 16
#define COOPERATIVE_PLAYER_COLLISIONS_HELP 21
#define SERVER_PASSWORD_HELP 23
#define MAXIMUM_PLAYERS_SLOW_HELP 28
#define COOPERATIVE_FIRETEAM_HELP 29
#define COOPERATIVE_OPTIONS_HELP 31

static long const cooperative_enemies_percentages[] = {25, 50, 100, 150, 200};
static long const cooperative_enemies_multipliers[] = {2, 4, 8, 16, 32};

/* Return the nearest listed amount; ties keep the smaller choice. */
static short coop_enemies_choice(char const *mode, long per_player, long multiplier)
{
	long const *amounts;
	long value;
	short index, best = 0, offset, count;

	if (!_stricmp(mode, "per_player"))
	{
		amounts = cooperative_enemies_percentages;
		count = NUMBEROF(cooperative_enemies_percentages);
		value = per_player;
		offset = 1;
	}
	else if (!_stricmp(mode, "multiplier"))
	{
		amounts = cooperative_enemies_multipliers;
		count = NUMBEROF(cooperative_enemies_multipliers);
		value = multiplier;
		offset = 1 + NUMBEROF(cooperative_enemies_percentages);
	}
	else
		return 0;
	for (index = 1; index < count; index++)
		if ((double)value > ((double)amounts[index] + amounts[best]) / 2.0)
			best = index;
	return offset + best;
}

/* Amount zero means NONE: neither amount key is written. */
static char const *coop_enemies_apply(short choice, long *amount)
{
	choice = (short)PIN(choice, 0, NUMBEROF(cooperative_enemies_percentages) + NUMBEROF(cooperative_enemies_multipliers));
	*amount = 0;
	if (!choice)
		return "none";
	if (choice <= NUMBEROF(cooperative_enemies_percentages))
	{
		*amount = cooperative_enemies_percentages[choice - 1];
		return "per_player";
	}
	*amount = cooperative_enemies_multipliers[choice - 1 - NUMBEROF(cooperative_enemies_percentages)];
	return "multiplier";
}

static short coop_friendly_fire_choice(char const *players, boolean allies)
{
	return (_stricmp(players, "off") ? 1 : 0) | (allies ? 2 : 0);
}

static char const *coop_friendly_fire_apply(short choice, char const *players, boolean *allies)
{
	*allies = (choice & 2) != 0;
	if (!(choice & 1))
		return "off";
	if (!_stricmp(players, "shields_only") || !_stricmp(players, "explosives_only"))
		return players;
	return "on";
}

static void coop_options_init(struct widget_instance *screen)
{
	struct widget_instance *spinner = named(screen, "extra_enemies_spinner", 0);

	if (spinner)
		spinner->parameters.list.selected_index = coop_enemies_choice(config_string("network.coop_enemies_mode"),
			config_integer("network.coop_enemies"), config_integer("network.coop_enemies_multiplier"));
	spinner = named(screen, "friendly_fire_spinner", 0);
	if (spinner)
		spinner->parameters.list.selected_index = coop_friendly_fire_choice(config_string("network.coop_friendly_fire"),
			config_boolean("network.coop_ally_friendly_fire"));
}

static void coop_options_save(struct widget_instance *screen)
{
	struct widget_instance *spinner = named(screen, "extra_enemies_spinner", 0);

	if (spinner)
	{
		long amount;
		char text[32];
		char const *mode = coop_enemies_apply(spinner->parameters.list.selected_index, &amount);

		config_write("network.coop_enemies_mode", mode);
		if (amount)
		{
			snprintf(text, sizeof(text), "%ld", amount);
			config_write(!strcmp(mode, "per_player") ? "network.coop_enemies" : "network.coop_enemies_multiplier", text);
		}
	}
	spinner = named(screen, "friendly_fire_spinner", 0);
	if (spinner)
	{
		short choice = (short)PIN(spinner->parameters.list.selected_index, 0, 3);
		boolean allies;
		char const *players = coop_friendly_fire_apply(choice, config_string("network.coop_friendly_fire"), &allies);

		config_write("network.coop_friendly_fire", players);
		config_write("network.coop_ally_friendly_fire", allies ? "true" : "false");
	}
}

/* Legacy player-only rules remain valid config values for the server. */
static short const cooperative_friendly_fire_modes[] =
{
	_friendly_fire_off, _friendly_fire_on, _friendly_fire_shields_only, _friendly_fire_explosives_only
};

/* the most players Server Setup shows and sets: the multiplayer game's, or
the co-op game's (COOPERATIVE_DEFAULT_PLAYERS the first time in each game
hosted: multiplayer_host) */
static short maximum_players_start(short most)
{
	short index, start = 0;
	long capacity = player_capacity();

	for (index = 0; index < NUMBEROF(maximum_players); index++)
	{
		if (maximum_players[index] <= most && (capacity <= 0 || maximum_players[index] <= capacity))
			start = index;
	}
	return start;
}

static short *server_settings_maximum_players_index(void)
{
	if (!hosting_cooperative())
	{
		if (!multiplayer.maximum_players_set)
		{
			multiplayer.maximum_players_index = maximum_players_start(maximum_players[NUMBEROF(maximum_players) - 1]);
			multiplayer.maximum_players_set = TRUE;
		}
		return &multiplayer.maximum_players_index;
	}
	if (!multiplayer.cooperative_maximum_players_set)
	{
		multiplayer.cooperative_maximum_players_index = maximum_players_start(COOPERATIVE_DEFAULT_PLAYERS);
		multiplayer.cooperative_maximum_players_set = TRUE;
	}
	return &multiplayer.cooperative_maximum_players_index;
}

/* Server Setup's PUBLIC GAME, OFF: the multiplayer game's (as
network.host_public started it), or co-op's, saved in network.coop_public */
static boolean server_settings_private(void)
{
	return hosting_cooperative() ? !config_boolean("network.coop_public") : multiplayer.game_private;
}

static void server_settings_private_set(boolean private_game)
{
	if (!hosting_cooperative())
		multiplayer.game_private = private_game;
	else if (private_game != server_settings_private() &&
		!config_write("network.coop_public", private_game ? "false" : "true"))
	{
		platform_log("menus: could not write network.coop_public to config.toml");
	}
}

/* "server settings init": the game's name (player 1's, else the one given
last), the most players, the gametype's copy (once: the screen is made
again on coming back from an option's screen) */
static boolean server_settings_initialize(struct widget_instance *list)
{
	struct widget_instance *spinner = named(list, "max_players_spinner", 0);

	/* (co-op has no gametype to edit) */
	if (!hosting_cooperative())
		gametype_setup_begin();
	if (!multiplayer.game_name[0] && player_ui_get_active_player_profile_index(0) != NONE)
	{
		struct player_profile profile;

		player_ui_get_active_player_profile(0, &profile);
		ustrncpy_terminated(multiplayer.game_name, profile.player_name, NUMBEROF(multiplayer.game_name));
	}
	if (spinner)
		spinner->parameters.list.selected_index = *server_settings_maximum_players_index();
	/* (PUBLIC or PRIVATE: this game's; the screen is made again on coming
	back from an option's screen) */
	if ((spinner = named(list, "listing_spinner", 0)) != NULL)
		spinner->parameters.list.selected_index = server_settings_private() ? 1 : 0;
	p2p_set_hosting_public(multiplayer.mode == _multiplayer_mode_host_internet && !server_settings_private());
	return TRUE;
}

static void wide_to_text(wchar_t const *wide, char *text, short size)
{
	short index;

	for (index = 0; wide[index] && index < size - 1; index++)
		text[index] = wide[index] < 0x80 ? (char)wide[index] : '?';
	text[index] = 0;
}

/* CO-OP OPTIONS saves its config bindings on OK; ordinary Back cancels,
as on the gametype option pages. */
static void coop_options_update(struct widget_instance *list)
{
	struct widget_instance *spinner;

	settings_help(list);
	/* Each rule's help follows its spinner choice. */
	if ((spinner = named(list, "friendly_fire_spinner", 0)) != NULL)
	{
		short choice = (short)PIN(spinner->parameters.list.selected_index, 0, 3);
		struct widget_instance *help = list->parameters.list.extended_description;

		if (help && list->focused_child == named(list, "op_friendly_fire", 0))
			help->parameters.text_box.string_list_index = (short)(COOPERATIVE_FRIENDLY_FIRE_HELP + choice);
	}
	if ((spinner = named(list, "extra_enemies_spinner", 0)) != NULL)
	{
		struct widget_instance *help = list->parameters.list.extended_description;
		long amount;
		char const *mode = coop_enemies_apply(spinner->parameters.list.selected_index, &amount);
		short mode_index = !strcmp(mode, "none") ? 0 : !strcmp(mode, "per_player") ? 1 : 2;

		if (help && list->focused_child == named(list, "op_extra_enemies", 0))
			help->parameters.text_box.string_list_index = (short)(COOPERATIVE_EXTRA_ENEMIES_HELP + mode_index);
	}
	/* ... and its PLAYER COLLISIONS, below them: ON or OFF, its help its
	choice's */
	if ((spinner = named(list, "player_collisions_spinner", 0)) != NULL)
	{
		short choice = (short)PIN(spinner->parameters.list.selected_index, 0, 1);
		struct widget_instance *help = list->parameters.list.extended_description;

		if (help && list->focused_child == named(list, "op_player_collisions", 0))
			help->parameters.text_box.string_list_index = (short)(COOPERATIVE_PLAYER_COLLISIONS_HELP + choice);
	}
	if ((spinner = named(list, "fireteam_spinner", 0)) != NULL)
	{
		short choice = (short)PIN(spinner->parameters.list.selected_index, 0, 1);
		struct widget_instance *help = list->parameters.list.extended_description;

		if (help && list->focused_child == named(list, "op_fireteam", 0))
			help->parameters.text_box.string_list_index = (short)(COOPERATIVE_FIRETEAM_HELP + choice);
	}
}

/* Server Setup's rows in order. Rows that are hidden (a co-op game's gametype rows, a LAN game's listing and
password) close up: each shown row takes the next slot, at the pitch of the first two rows' offsets. */
static void server_settings_pack_rows(struct widget_instance *list)
{
	static char const *const rows[] =
	{
		"op_server_name", "op_max_players", "op_game_type", "op_coop_options", "op_gametype_options",
		"op_listing", "op_password", "op_start_game",
	};
	struct widget_instance *first = named(list, rows[0], 0);
	struct widget_instance *second = named(list, rows[1], 0);
	short slot = 0, row;

	if (!first || !second || second->vertical_offset <= first->vertical_offset)
		return;
	for (row = 0; row < NUMBEROF(rows); row++)
	{
		struct widget_instance *widget = named(list, rows[row], 0);

		if (widget && widget->visible)
			widget->vertical_offset = first->vertical_offset + slot++ * (second->vertical_offset - first->vertical_offset);
	}
}

/* "server settings update" */
static void server_settings_update(struct widget_instance *list)
{
	struct widget_instance *spinner = named(list, "max_players_spinner", 0);
	struct widget_instance *row = named(list, "op_server_name", 0);
	char text[TEXT_FIELD_LENGTH];

	if (spinner)
		*server_settings_maximum_players_index() = (short)PIN(spinner->parameters.list.selected_index, 0,
			NUMBEROF(maximum_players) - 1);
	wide_to_text(multiplayer.game_name, text, sizeof(text));
	text_field_show(named(list, "server_name_value", 0), text, text_field_editing(row));
	if (multiplayer.mode != _multiplayer_mode_host_internet)
		text[0] = 0; /* (a LAN game has no join code, so the line is blank) */
	/* (an invite reaches no one without a broker) */
	else if (p2p_servers_status() == HALO_INTERNET_SERVERS_UNREACHABLE)
		snprintf(text, sizeof(text), "COULDN'T REACH THE MATCHMAKING SERVERS");
	else if (!p2p_host_code(text, sizeof(text)))
		snprintf(text, sizeof(text), "MADE WHEN THE GAME STARTS");
	else
	{
		/* (the join code, which Direct Link's ENTER CODE takes; Enter still
		copies the whole link) */
		char code[16];

		snprintf(code, sizeof(code), "%s", text);
		snprintf(text, sizeof(text), "JOIN CODE %s", code);
	}
	text_field_show(named(screen_of(list), "invite_value", 0), text, FALSE);
	{
		wchar_t type[ROW_TEXT_LENGTH];

		gametype_setup_type(type);
		text_set(named(list, "game_type_value", 0), type);
	}
	settings_help(list);
	if (list->parameters.list.extended_description &&
		(list->focused_child == named(list, "op_game_type", 0) ||
		list->focused_child == named(list, "op_gametype_options", 0)))
		list->parameters.list.extended_description->parameters.text_box.string_list_index = 4;
	/* MAXIMUM PLAYERS past the warning threshold (player_capacity()) says so */
	if (spinner && list->focused_child == named(list, "op_max_players", 0) && list->parameters.list.extended_description &&
		player_capacity_exceeded(maximum_players[*server_settings_maximum_players_index()]))
		list->parameters.list.extended_description->parameters.text_box.string_list_index = MAXIMUM_PLAYERS_SLOW_HELP;
	{
		boolean cooperative = hosting_cooperative();
		short row;

		for (row = 0; row < NUMBEROF(server_settings_gametype_rows); row++)
			visible_set(named(list, server_settings_gametype_rows[row], 0), !cooperative);
		visible_set(named(list, "op_coop_options", 0), cooperative);
		if (cooperative && list->parameters.list.extended_description &&
			list->focused_child == named(list, "op_coop_options", 0))
			list->parameters.list.extended_description->parameters.text_box.string_list_index = COOPERATIVE_OPTIONS_HELP;
	}
	/* PUBLIC GAME (an internet game's): ON, listed in everyone's server
	browser, or OFF, for this game. Its help is its choice's */
	visible_set(named(list, "op_listing", 0), multiplayer.mode == _multiplayer_mode_host_internet &&
		config_boolean("network.online") && config_boolean("network.public_lobby"));
	if ((spinner = named(list, "listing_spinner", 0)) != NULL && named(list, "op_listing", 0)->visible)
	{
		boolean public = spinner->parameters.list.selected_index == 0;
		struct widget_instance *help = list->parameters.list.extended_description;

		server_settings_private_set(!public);
		p2p_set_hosting_public(public);
		if (help && list->focused_child == named(list, "op_listing", 0))
			help->parameters.text_box.string_list_index = (short)(10 + spinner->parameters.list.selected_index);
	}
	/* PASSWORD (a PUBLIC internet game's): its stars, NONE if it has none */
	row = named(list, "op_password", 0);
	visible_set(row, named(list, "op_listing", 0) && named(list, "op_listing", 0)->visible &&
		!server_settings_private());
	if (row && !row->visible && text_field_editing(row))
		text_field_end(FALSE);
	if (row && row->visible)
	{
		struct widget_instance *help = list->parameters.list.extended_description;
		short index;

		for (index = 0; multiplayer.game_password[index] && index < (short)sizeof(text) - 1; index++)
			text[index] = '*';
		text[index] = 0;
		text_field_show(named(list, "password_value", 0), index ? text : "NONE", text_field_editing(row));
		if (help && list->focused_child == row)
			help->parameters.text_box.string_list_index = SERVER_PASSWORD_HELP;
	}
	server_settings_pack_rows(list);
}

static void server_password_done(char const *text)
{
	snprintf(multiplayer.game_password, sizeof(multiplayer.game_password), "%s", text);
}

/* "ss edit server password" (its row's A: begins, or ends) */
static boolean server_password_edit(struct widget_instance *row)
{
	if (text_field_editing(row))
	{
		text_field_finish(FALSE);
		return TRUE;
	}
	text_field_begin_masked(row, multiplayer.game_password, PASSWORD_LENGTH, server_password_done);
	return TRUE;
}

/* "ss edit server name" (its row's A: begins, or ends) */
static boolean server_name_edit(struct widget_instance *row)
{
	char text[TEXT_FIELD_LENGTH];

	if (text_field_editing(row))
	{
		text_field_finish(FALSE);
		return TRUE;
	}
	wide_to_text(multiplayer.game_name, text, sizeof(text));
	text_field_begin(row, text, NUMBEROF(multiplayer.game_name) - 1, game_name_done);
	return TRUE;
}

#ifdef HALO_IOS
void console_notice(const char *format, ...);

/* The Mac has neither the Invite card nor a share sheet: there the link is copied, and the game's notice says so. The
lobby goes on running under it, which a box that waits for OK would not allow. */
static void invite_copied(void)
{
	if (halo_host_flag("HALO_HOST_MAC"))
		console_notice("Invite link copied");
}
#endif

/* "ss copy invite" */
static boolean invite_copy(void)
{
	char link[TEXT_FIELD_LENGTH], code[16];

	if (!p2p_invite_link(link, sizeof(link)))
		return campaign_fail();
	p2p_host_code(code, sizeof(code));
	if (!posix_show_invite(link, code))
	{
		platform_clipboard_set(link);
#ifdef HALO_IOS
		if (posix_share_link(link))
			invite_copied();
#endif
	}
	ui_play_audio_feedback_sound(SOUND_FORWARD);
	return TRUE;
}

/* "port lobby share" (the lobby's Y, Apple builds): the Invite card,
with the existing sharing path where the card is not available. */
static boolean lobby_share(void)
{
#ifdef HALO_IOS
	char link[TEXT_FIELD_LENGTH], code[16];

	if (!global_network_game_server_get() || !p2p_invite_link(link, sizeof(link)))
		return campaign_fail();
	p2p_host_code(code, sizeof(code));
	if (!posix_show_invite(link, code))
	{
		if (!posix_share_link(link))
			return campaign_fail();
		invite_copied();
	}
	ui_play_audio_feedback_sound(SOUND_FORWARD);
#endif
	return TRUE;
}

/* Read stored rules at START GAME even when CO-OP OPTIONS was never opened. */
static void server_coop_rules_apply(void)
{
	char const *value = config_string("network.coop_friendly_fire");
	char const *const values[] = { "off", "on", "shields_only", "explosives_only" };
	short choice, friendly_fire = _friendly_fire_off;

	for (choice = 0; choice < NUMBEROF(values); choice++)
		if (!_stricmp(value, values[choice]))
			friendly_fire = cooperative_friendly_fire_modes[choice];
	network_game_server_port_set_cooperative_friendly_fire(friendly_fire);
	network_game_server_port_set_cooperative_player_collisions(config_boolean("network.coop_player_collisions"));
	network_game_server_port_set_cooperative_ally_friendly_fire(config_boolean("network.coop_ally_friendly_fire"));
}

/* "ss start game": the settings given the server, then the lobby */
static boolean server_start(void)
{
	if (text_field_editing(NULL))
		text_field_end(TRUE);
	network_game_server_port_set_settings(multiplayer.game_name,
		maximum_players[PIN(*server_settings_maximum_players_index(), 0, NUMBEROF(maximum_players) - 1)]);
	/* (its listing's password: a PUBLIC internet game's, else none) */
	p2p_set_hosting_password(multiplayer.mode == _multiplayer_mode_host_internet && !server_settings_private() ?
		multiplayer.game_password : NULL);
	network_game_server_port_set_host_options(config_boolean("network.follow_camera"),
		config_boolean("network.team_changes"));
	/* the gametype as Server Setup's options left it (co-op keeps its own,
	and its FRIENDLY FIRE) */
	if (hosting_cooperative())
	{
		gametype_setup_end();
		server_coop_rules_apply();
	}
	else if (!gametype_setup_apply())
		return campaign_fail();
	return global_network_game_server_get() != NULL;
}

/* Direct Link's line for an invite being joined (p2p_join_status) */
static void direct_link_status(wchar_t *text, short size, int stage, int seconds, int version)
{
	switch (stage)
	{
	case P2P_JOIN_STARTING:
		usnprintf(text, size - 1, L"Reaching the matchmaking servers...");
		break;
	case P2P_JOIN_ASKING:
		usnprintf(text, size - 1, L"Looking for the host's game... (%d s)", seconds);
		break;
	case P2P_JOIN_REACHING:
		usnprintf(text, size - 1, L"Found the host. Connecting directly... (%d s)", seconds);
		break;
	case P2P_JOIN_CONNECTED:
		usnprintf(text, size - 1, L"%s", HOST_GAME_WAIT_TEXT);
		break;
	case P2P_JOIN_NO_SERVER:
		usnprintf(text, size - 1, L"Couldn't reach the matchmaking servers. Check your connection.");
		break;
	case P2P_JOIN_NOT_FOUND:
		usnprintf(text, size - 1, L"Couldn't find the host's game. It may have ended.");
		break;
	case P2P_JOIN_ENDED:
		usnprintf(text, size - 1, L"The host's game has ended.");
		break;
	case P2P_JOIN_NEW_INVITE:
		usnprintf(text, size - 1, L"This invite is out of date. Ask the host for a new link.");
		break;
	case P2P_JOIN_VERSION:
		usnprintf(text, size - 1, version > HALO_PORT_NETWORK_VERSION ?
			L"The host is on version %d and you are on %d. Update to join." :
			L"The host is on version %d, you're on %d. The host must update.", version, HALO_PORT_NETWORK_VERSION);
		break;
	case P2P_JOIN_NO_DIRECT:
		usnprintf(text, size - 1, L"Found the host, but your networks can't connect directly.");
		break;
	case P2P_JOIN_LOCAL_NETWORK:
		usnprintf(text, size - 1, L"Found the host. Allow Local Network for VISR in Settings.");
		break;
	default:
		text[0] = 0;
		break;
	}
	text[size - 1] = 0;
}

/* ---- the browser (Join Game > Server Browser, LAN, Direct Link): the
games found on the LAN, or (Direct Link) from internet play's peers
(reached by an invite link, the clipboard, or Discord) */

#define JOIN_GAME_LABELS "pc\\xbox\\main_menu\\multiplayer_type_select\\join_game\\join_game_ticker_labels"
enum { _join_game_label_servers = 6, _join_game_label_players, _join_game_label_page };

static boolean game_from_peer(struct advertised_game const *game)
{
	unsigned long address;

	return p2p_peer_address(game->xnaddr + 2, &address) != 0;
}

/* a fake game's pre-join lobby (debug.browser_fake_games, development builds only: prejoin_fake_open): the
advertisement made from a fake listing with a roster, so the pre-join lobby can be screenshot without a host. It is
no client's game, so it is under way, of the plain kind, and never joined (preview_join) */
static struct
{
	boolean active;
	struct advertised_game game;
} prejoin_fake;

static boolean prejoin_fake_game(struct advertised_game const *game)
{
	return prejoin_fake.active && game == &prejoin_fake.game;
}

static boolean advertised_in_progress(struct advertised_game *game)
{
	if (prejoin_fake_game(game))
		return TRUE;
	return network_game_client_advertised_game_in_progress(global_network_game_client_get(), game);
}


/* ---------- chip rows (LAYOUTS.md "chip row"; the rules are halo_ui_chip_row.h's)

A chip row is a column list the menus' data marks (chip_row=, naming the widget its Down leaves to), whose members
say what they are (chip="tab N" or "action"); nothing here knows a row or a member by its name or its screen. The
screen that owns a row binds it each frame (chip_row_update) with its state and two answers: what choosing a tab does,
and how its content takes the focus. */

/* probe-region: chip rows */
struct chip_owner
{
	/* a tab was chosen (the state already says so) */
	void (*select)(struct widget_instance *row, int group, int tab);
	/* the focus onto the content's current item; FALSE when the content cannot hold it (nothing in it) */
	boolean (*content_focus)(struct widget_instance *row, struct widget_instance *content);
};

/* one binding per live chip row; a row's binding is dropped when the engine deletes it (ui_widget_port_widget_deleted),
so two rows on one screen never evict each other */
#define CHIP_BINDING_COUNT 8
static struct chip_binding
{
	struct widget_instance *row;
	long tag;
	struct halo_ui_chip_row *state;
	struct chip_owner const *owner;
} chip_bindings[CHIP_BINDING_COUNT];

static struct halo_menu_meta const *meta_of(struct widget_instance const *widget)
{
	return pc_menu_meta(widget ? widget->definition_tag_index : NONE);
}

/* the child of a chip (or of its count's box) that plays a part (enum halo_menu_chip_part), NULL if none does */
static struct widget_instance *chip_part_of(struct widget_instance *parent, int part)
{
	struct widget_instance *child;

	for (child = parent ? parent->child : NULL; child; child = child->next)
		if (meta_of(child)->chip_part == part)
			return child;
	return NULL;
}

static boolean chip_row_is(struct widget_instance const *widget)
{
	return widget && meta_of(widget)->chip_row != NONE;
}

static struct chip_binding *chip_binding_of(struct widget_instance const *row)
{
	short index;

	for (index = 0; row && index < NUMBEROF(chip_bindings); index++)
	{
		if (chip_bindings[index].row == row && chip_bindings[index].tag == row->definition_tag_index)
			return &chip_bindings[index];
	}
	return NULL;
}

static void chip_binding_let_go(int index)
{
	memset(&chip_bindings[index], 0, sizeof(chip_bindings[index]));
}

/* (a screen closed under a field being typed in, as an invite or the host's start does: a widget later made at the
same address must not be taken for the field, nor its text entry stay up over a game) */
static void text_field_let_go(int index)
{
	(void)index;
	text_field_end(FALSE);
}

/* every pointer this file keeps to a widget (ui_widget_kept.h); ui_widget.c calls this for each widget deleted */
void ui_widget_port_widget_deleted(struct widget_instance *widget)
{
	static struct ui_widget_kept const kept[] =
	{
		UI_WIDGET_KEPT_IN(chip_bindings, chip_bindings[0].row, chip_binding_let_go),
		UI_WIDGET_KEPT(text_field.row, text_field_let_go),
		/* (the Map screen's list: its strip is looked up in it) */
		UI_WIDGET_KEPT(map_list.grid_list, NULL),
	};

	ui_widget_kept_forget(kept, NUMBEROF(kept), widget);
}

/* a member's group (-1 for an action) and its place in it, counted over the row's members before it */
static boolean chip_member_place(struct widget_instance const *member, int *group, int *index)
{
	struct halo_menu_meta const *meta = meta_of(member);
	struct widget_instance const *other;

	if (!member || !member->parent || !meta->chip || !chip_row_is(member->parent))
		return FALSE;
	*group = meta->chip == HALO_MENU_CHIP_TAB ? meta->chip_group : -1;
	*index = 0;
	for (other = member->parent->child; other && other != member; other = other->next)
	{
		struct halo_menu_meta const *before = meta_of(other);

		if (before->chip == meta->chip && (meta->chip != HALO_MENU_CHIP_TAB || before->chip_group == meta->chip_group))
			(*index)++;
	}
	return TRUE;
}

/* the row's member at a group (-1: the actions) and place */
static struct widget_instance *chip_member_at(struct widget_instance *row, int group, int index)
{
	struct widget_instance *member;

	for (member = row ? row->child : NULL; member; member = member->next)
	{
		int member_group, member_index;

		if (chip_member_place(member, &member_group, &member_index) && member_group == group && member_index == index)
			return member;
	}
	return NULL;
}

/* a descendant whose definition is the tag (the widget a chip row names) */
static struct widget_instance *widget_with_tag(struct widget_instance *widget, long tag)
{
	struct widget_instance *child, *found;

	for (child = widget ? widget->child : NULL; child; child = child->next)
	{
		if (child->definition_tag_index == tag)
			return child;
		found = widget_with_tag(child, tag);
		if (found)
			return found;
	}
	return NULL;
}

/* the screen's chip row whose Down leaves to this widget (the row above it), else NULL */
static struct widget_instance *chip_row_above(struct widget_instance *screen, struct widget_instance *below)
{
	struct widget_instance *child, *found;

	for (child = screen ? screen->child : NULL; below && child; child = child->next)
	{
		if (chip_row_is(child) && meta_of(child)->chip_row == below->definition_tag_index)
			return child;
		found = chip_row_above(child, below);
		if (found)
			return found;
	}
	return NULL;
}

static boolean chip_row_enter(struct widget_instance *row);
static boolean chip_row_leave(struct widget_instance *row);

/* The row bound to its owner's state, each frame, and drawn from it: each member's frame (disabled, selected,
focused), its disabled flag, and its caption (the member's own text in its menu file, never changed by its count),
set in its blue text and in the white text shown while the tab is
selected; a tab with a count in `counts` (one for each member in order, or NULL; NONE while not known) shows its
caption alone with the count beside it in a box of its own, else the caption by itself (halo_ui_chip_count_parts;
neither caption has text of its own: the engine draws a text widget's own text over what code sets). A rescan that disabled a selected tab has
already been settled by the owner; the invariants are checked (and logged) here. A focused member that became
disabled hands the focus to the row's entry, or to the content when the row is dead. */
static void chip_row_update(struct widget_instance *row, struct halo_ui_chip_row *state, struct chip_owner const *owner,
	int const *counts)
{
	struct chip_binding *binding = chip_binding_of(row);
	struct widget_instance *member;
	short slot, place = 0;
	boolean focus_lost = FALSE;
	static boolean logged;

	if (!row || !state)
		return;
	if (!binding)
	{
		for (slot = 0; slot < NUMBEROF(chip_bindings) && chip_bindings[slot].row; slot++)
			;
		if (slot == NUMBEROF(chip_bindings))
		{
			platform_log("menus: more live chip rows than bindings");
			return;
		}
		binding = &chip_bindings[slot];
	}
	binding->row = row;
	binding->tag = row->definition_tag_index;
	binding->state = state;
	binding->owner = owner;
	if (!halo_ui_chip_row_valid(state) && !logged)
	{
		logged = TRUE;
		platform_log("menus: a chip row's state breaks its invariants (a group with no enabled tab, or a disabled tab selected)");
	}
	for (member = row->child; member; member = member->next, place++)
	{
		int group, index;
		boolean enabled, selected, shown, focused = row->focused_child == member && row->parent &&
			row->parent->focused_child == row;
		wchar_t text[16];
		wchar_t const *caption;
		struct widget_instance *label = chip_part_of(member, HALO_MENU_CHIP_PART_CAPTION);
		struct widget_instance *white = chip_part_of(member, HALO_MENU_CHIP_PART_CAPTION_SELECTED);

		if (!chip_member_place(member, &group, &index))
			continue;
		shown = !halo_ui_chip_group_hidden(state, group);
		enabled = shown && (group < 0 ? halo_ui_chip_action_enabled(state, index) :
			halo_ui_chip_tab_enabled(state, group, index));
		selected = group >= 0 && state->group[group].selected == index;
		if (!enabled && focused)
			focus_lost = TRUE;
		visible_set(member, shown);
		member->disabled = !enabled;
		member->animation.current_frame_index = (short)halo_ui_chip_frame(selected,
			ui_widget_port_draws_focus(HALO_MENU_FOCUS_CHIP, focused), enabled);
		if (label && label->type == 1)
		{
			/* (a member with a count also has the caption alone in both colors and the count's box:
			   menu_geometry.chip_parts) */
			struct widget_instance *alone = chip_part_of(member, HALO_MENU_CHIP_PART_ALONE);
			struct widget_instance *alone_white = chip_part_of(member, HALO_MENU_CHIP_PART_ALONE_SELECTED);
			struct widget_instance *box = chip_part_of(member, HALO_MENU_CHIP_PART_COUNT_BOX);
			int count = counts && place < HALO_UI_CHIP_MEMBERS ? counts[place] : NONE;
			unsigned parts = halo_ui_chip_count_parts(box && count != NONE, selected);

			caption = pc_menu_widget_text(member->definition_tag_index);
			text_set(label, caption);
			visible_set(label, (parts & HALO_UI_CHIP_PART_CAPTION) != 0);
			if (white && white->type == 1)
			{
				text_set(white, caption);
				visible_set(white, (parts & HALO_UI_CHIP_PART_CAPTION_SELECTED) != 0);
			}
			visible_set(alone, (parts & HALO_UI_CHIP_PART_ALONE) != 0);
			visible_set(alone_white, (parts & HALO_UI_CHIP_PART_ALONE_SELECTED) != 0);
			visible_set(box, (parts & HALO_UI_CHIP_PARTS_COUNT_BOX) != 0);
			if (box)
			{
				struct widget_instance *value = chip_part_of(box, HALO_MENU_CHIP_PART_VALUE);
				struct widget_instance *value_selected = chip_part_of(box, HALO_MENU_CHIP_PART_VALUE_SELECTED);

				/* (the box takes no focus and no pointer, so the count keeps its color on a focused chip) */
				box->disabled = TRUE;
				text[0] = 0;
				if (count != NONE)
					usnprintf(text, NUMBEROF(text) - 1, L"%d", count);
				text_set(value, text);
				visible_set(value, (parts & HALO_UI_CHIP_PART_VALUE) != 0);
				text_set(value_selected, text);
				visible_set(value_selected, (parts & HALO_UI_CHIP_PART_VALUE_SELECTED) != 0);
			}
		}
	}
	if (focus_lost && !chip_row_enter(row))
		chip_row_leave(row);
}

/* the focus onto the row's entry (halo_ui_chip_enter_group, else its first enabled action); FALSE for a dead row,
which takes no focus from a controller or a keyboard */
static boolean chip_row_enter(struct widget_instance *row)
{
	struct chip_binding *binding = chip_binding_of(row);
	struct widget_instance *member = NULL;
	int group;

	if (!binding)
		return FALSE;
	group = halo_ui_chip_enter_group(binding->state);
	if (group >= 0)
		member = chip_member_at(row, group, binding->state->group[group].selected);
	else if (halo_ui_chip_enter_action(binding->state) >= 0)
		member = chip_member_at(row, -1, halo_ui_chip_enter_action(binding->state));
	if (!member)
		return FALSE;
	focus_chain(member);
	return TRUE;
}

/* Down from the row: its content takes the focus on its current item (the owner's answer); a chip row under it is
entered, or passed through when dead. FALSE when nothing below can take it: the focus stays on the row. */
static boolean chip_row_leave(struct widget_instance *row)
{
	struct chip_binding *binding = chip_binding_of(row);
	struct widget_instance *target;
	short depth;

	for (depth = 0; row && binding && depth < 4; depth++)
	{
		target = widget_with_tag(screen_of(row), meta_of(row)->chip_row);
		if (!target)
			return FALSE;
		if (!chip_row_is(target))
			return binding->owner && binding->owner->content_focus && binding->owner->content_focus(row, target);
		if (chip_row_enter(target))
			return TRUE;
		row = target;
		binding = chip_binding_of(row);
	}
	return FALSE;
}

/* Up from the content's top, or from a chip row: the row above, or past a dead one the row above that. FALSE when
there is none to take the focus. */
static boolean chip_row_up(struct widget_instance *from)
{
	struct widget_instance *screen = screen_of(from);
	struct widget_instance *row = chip_row_above(screen, from);
	short depth;

	for (depth = 0; row && depth < 4; depth++)
	{
		if (chip_row_enter(row))
			return TRUE;
		row = chip_row_above(screen, row);
	}
	return FALSE;
}

/* "port chip select": A on a tab chooses it in its group (on the one selected, or a disabled one, nothing happens) */
static boolean chip_select(struct widget_instance *member)
{
	struct widget_instance *row = member ? member->parent : NULL;
	struct chip_binding *binding = chip_binding_of(row);
	int group, index;

	if (!binding || !chip_member_place(member, &group, &index) || group < 0)
		return TRUE;
	if (!halo_ui_chip_select(binding->state, group, index))
		return TRUE;
	if (binding->owner && binding->owner->select)
		binding->owner->select(row, group, index);
	ui_play_audio_feedback_sound(SOUND_FORWARD);
	return TRUE;
}

/* the row of a widget that is a chip row or one of its members, else NULL */
static struct widget_instance *chip_row_holding(struct widget_instance *widget)
{
	return chip_row_is(widget) ? widget : widget && chip_row_is(widget->parent) ? widget->parent : NULL;
}

/* port (ui_widget.c): whether a controller's or a keyboard's left and right pass over this child of a menu file's
column list: a chip of a dead group, or a disabled one (disabled children are passed over as labels already) */
boolean ui_widget_port_focus_passes_over(struct widget_instance *widget)
{
	struct chip_binding *binding = widget ? chip_binding_of(widget->parent) : NULL;
	int group, index;

	return binding && chip_member_place(widget, &group, &index) &&
		halo_ui_chip_passes_over(binding->state, group, index);
}

/* port (ui_widget.c): whether the screen's focus ends on a tab already selected in its group, whose A does nothing,
so the bar shows no SELECT for it */
boolean ui_widget_port_focus_is_selected_tab(struct widget_instance *widget)
{
	struct chip_binding *binding;
	int group, index;

	while (widget && widget->parent)
		widget = widget->parent;
	while (widget && widget->focused_child)
		widget = widget->focused_child;
	binding = widget ? chip_binding_of(widget->parent) : NULL;
	return binding && chip_member_place(widget, &group, &index) && group >= 0 &&
		binding->state->group[group].selected == index;
}

/* The focus held on the first shown group's selected tab, dead row or not: when neither the row nor its content can take
the focus (no disc and no custom maps), it has to be somewhere. */
static void chip_row_hold(struct widget_instance *row)
{
	struct chip_binding *binding = chip_binding_of(row);
	int group = binding ? halo_ui_chip_hold_group(binding->state) : -1;
	struct widget_instance *member = group >= 0 ? chip_member_at(row, group, binding->state->group[group].selected) : NULL;

	if (member)
		focus_chain(member);
}


/* probe-region-end: chip rows */

/* probe-region: list_detail_component */
#define LIST_DETAIL_MAXIMUM_TABS 4

/* a list-detail screen's list: the items found, the first on the rows, the one last focused (the detail
panel's); those its filters hid; and how many each tab would show */
struct list_detail_state
{
	short count, first, chosen, hidden;
	short tab_counts[LIST_DETAIL_MAXIMUM_TABS];
	boolean shown; /* whether an entry has been found (the first took the focus) */
};

/* One list-and-detail screen (layout kind K6): a row of tabs over a windowed list, beside a detail panel. The list_detail_*
functions below take the kind, so a screen of the kind supplies this table and what reads its entries, not its own copies. */
struct list_detail_kind
{
	char const *list_name; /* the list's widget */
	char const *const *row_names; /* the list's rows, in window order, as the generator declares them (menu_geometry.h) */
	short row_count;
	/* the outlines that join the detail panel to a row: one for each row, then the panel's alone (menu_geometry.h) */
	char const *const *joint_names;
	/* the tabs: the one group of the screen's chip row (its state and what answers it), left to right */
	struct halo_ui_chip_row *chips;
	struct chip_owner const *chip_owner;
	char const *tab_setting; /* the setting that holds the chosen tab's value */
	char const *const *tab_values;
	short tab_count;
	struct list_detail_state *state;
	/* filters and sorts the entries again, counting what each tab would show into the state's tab_counts; returns the
	count */
	short (*read)(void);
	void (*row_fill)(struct widget_instance *row, short index); /* a shown row's cells, from the entry at this index */
	boolean (*row_unavailable)(short index); /* whether the entry's row is drawn dimmed */
	unsigned long (*row_entry)(short index); /* which entry it is, as a number that stays when the entries are sorted */
	/* the detail panel from the chosen entry; with none chosen, the status line shown in the list's place */
	void (*detail)(struct widget_instance *list, wchar_t const *status);
	void (*bar)(struct widget_instance *list); /* the button bar's state for the chosen entry */
	/* the kind's own work each frame, once the rows are filled and before the panels (NULL: none) */
	void (*tick)(struct widget_instance *list);
	/* the line shown in the list's place while it has no entries (empty text: none) */
	void (*status)(wchar_t *text, short size);
	/* A on a row (its place in the window, NONE off the rows), or a dialog's confirm of the chosen entry */
	boolean (*open)(struct widget_instance *widget, short controller, short row, boolean *widget_deleted,
		boolean confirmed);
};

/* Which of the kind's declared rows the widget is (its place in the window), else NONE: a row is a widget the generator
named as one, never a number read out of a name. */
static short list_detail_row_index(struct list_detail_kind const *kind, struct widget_instance *row)
{
	short index;

	for (index = 0; row && index < kind->row_count; index++)
		if (!strcmp(row->name, kind->row_names[index]))
			return index;
	return NONE;
}

static struct widget_instance *list_detail_list(struct list_detail_kind const *kind, struct widget_instance *widget)
{
	return named(screen_of(widget), kind->list_name, 0);
}

/* the kind's tabs: the chip row over its list (the row whose Down leaves to the list), not whichever row the screen
holds first */
static struct widget_instance *list_detail_tabs(struct list_detail_kind const *kind, struct widget_instance *widget)
{
	return chip_row_above(screen_of(widget), list_detail_list(kind, widget));
}

/* the rows the list has, which it scrolls a window of */
static short list_detail_rows(struct list_detail_kind const *kind, struct widget_instance *list)
{
	struct widget_instance *row;
	short rows = 0;

	for (row = list->child; row; row = row->next)
		rows += list_detail_row_index(kind, row) != NONE;
	return (short)PIN(rows, 1, LIST_DETAIL_MAXIMUM_ROWS);
}

/* the list's focus on a row (0 to LIST_DETAIL_MAXIMUM_ROWS - 1) */
static void list_detail_focus_row(struct list_detail_kind const *kind, struct widget_instance *list, short row)
{
	struct widget_instance *child;

	for (child = list->child; child; child = child->next)
	{
		if (list_detail_row_index(kind, child) == row)
		{
			focus_child(list, child);
			return;
		}
	}
}

static boolean list_detail_row_chosen(struct list_detail_kind const *kind, short row_index)
{
	return row_index + kind->state->first == kind->state->chosen;
}

/* The list's focus and its rows' frames. The rows are tabs: the entry chosen stays joined to the detail panel, whoever has
the focus, and the choice stays in the kind's state while the focus is on another panel. */
static void list_detail_focus(struct list_detail_kind const *kind, struct widget_instance *list)
{
	boolean held = list->parent->focused_child == list;
	struct widget_instance *focused = held ? list->focused_child : NULL;
	struct widget_instance *row;

	if (!held)
		list->focused_child = NULL;
	for (row = list->child; row; row = row->next)
	{
		short row_index = list_detail_row_index(kind, row);

		if (row_index != NONE)
			row->animation.current_frame_index = row->visible && list_detail_row_chosen(kind, row_index) ? 1 : 0;
	}
	if (!held || (focused && focused->visible && !focused->disabled))
		return;
	/* (the list shrank from under the focused row: the entry still chosen, which the panel shows, takes the focus) */
	if (kind->state->count)
		list_detail_focus_row(kind, list, (short)(kind->state->chosen - kind->state->first));
}

/* the tab the kind's setting names, else the first */
static short list_detail_tab(struct list_detail_kind const *kind)
{
	char const *value = config_string(kind->tab_setting);
	short tab;

	for (tab = 0; value && tab < kind->tab_count; tab++)
		if (!strcmp(value, kind->tab_values[tab]))
			return tab;
	return 0;
}

/* The tabs drawn: the chip row bound to the kind's state, the setting's tab selected, each tab with its count. */
static void list_detail_tabs_update(struct list_detail_kind const *kind, struct widget_instance *list)
{
	struct widget_instance *chips = list_detail_tabs(kind, list);
	int counts[HALO_UI_CHIP_TABS + HALO_UI_CHIP_ACTIONS];
	short index;

	if (!chips)
		return;
	kind->chips->group[0].selected = list_detail_tab(kind);
	/* (the generator left the caption room for a count no larger than this, whatever the kind can hold) */
	for (index = 0; index < NUMBEROF(counts); index++)
		counts[index] = index < kind->tab_count ? MIN(kind->state->tab_counts[index], HALO_UI_CHIP_COUNT_MAX) : NONE;
	chip_row_update(chips, kind->chips, kind->chip_owner, counts);
}

/* the whole focus (through the list's parents) on the chosen entry's row */
static void list_detail_chosen_focus(struct list_detail_kind const *kind, struct widget_instance *list)
{
	list_detail_focus_row(kind, list,
		(short)PIN(kind->state->chosen - kind->state->first, 0, list_detail_rows(kind, list) - 1));
	focus_chain(list->focused_child);
}

/* Before a button posted to the list: a row must have the focus even if the player moved to the tabs or the legend meanwhile. */
static void list_detail_ready_focus(struct list_detail_kind const *kind, struct widget_instance *list)
{
	if (list->focused_child)
		focus_chain(list->focused_child);
	else
		list_detail_chosen_focus(kind, list);
}

/* A tab chosen (the kind's chip row says so already): its value is written, and the list starts again from its first
entry. */
static void list_detail_tab_chosen(struct list_detail_kind const *kind, struct widget_instance *row, int tab)
{
	struct widget_instance *list = list_detail_list(kind, row);

	config_write(kind->tab_setting, kind->tab_values[PIN(tab, 0, kind->tab_count - 1)]);
	kind->state->first = kind->state->chosen = 0;
	kind->state->count = kind->read();
	if (list)
	{
		/* (the kind's read may have kept its chosen entry: its row then, else the first) */
		list_detail_focus_row(kind, list,
			(short)PIN(kind->state->chosen - kind->state->first, 0, MAX(0, list_detail_rows(kind, list) - 1)));
		list_detail_tabs_update(kind, list);
	}
}

/* Down from the tabs: the chosen entry's row; with no entries the list cannot hold the focus. */
static boolean list_detail_content_focus(struct list_detail_kind const *kind, struct widget_instance *list)
{
	if (!list || !kind->state->count)
		return FALSE;
	list_detail_chosen_focus(kind, list);
	return TRUE;
}

/* Left from the detail panel: the chosen entry's row, else (an empty list) the tabs. */
static boolean list_detail_detail_left(struct list_detail_kind const *kind, struct widget_instance *widget)
{
	struct widget_instance *chips = list_detail_tabs(kind, widget);

	if (!list_detail_content_focus(kind, list_detail_list(kind, widget)) && chips)
		chip_row_enter(chips);
	return TRUE;
}

/* Up and down in the list: the focus moves between rows, the window scrolls at its ends, and up from the first entry
reaches the first tab. */
static boolean list_detail_rows_navigation(struct list_detail_kind const *kind, struct widget_instance *widget, boolean down)
{
	struct list_detail_state *state = kind->state;
	struct widget_instance *list = list_detail_list(kind, widget);
	short row = list ? list_detail_row_index(kind, list->focused_child) : NONE;
	short rows = list ? list_detail_rows(kind, list) : 0;

	if (!list)
		return TRUE;
	if (!down && (row <= 0 || !state->count))
	{
		if (state->first > 0)
			state->first--;
		else
			chip_row_up(list);
	}
	else if (down && (row == rows - 1 || row + state->first + 1 >= state->count))
	{
		if (state->first + rows < state->count)
			state->first++;
	}
	else
		list_detail_focus_row(kind, list, (short)PIN(row + (down ? 1 : -1), 0, rows - 1));
	state->chosen = (short)(state->first + MAX(0, list_detail_row_index(kind, list->focused_child)));
	return TRUE;
}

/* Left and right in the list (a row has no left or right of its own): the tab before or after the selected one is
selected as A on it would (halo_ui_chip_select), around the ends as the chip row's own focus goes, and the focus stays
in the list on the row it was on. The entry chosen is the one at the same place in the new tab's list, or its last where
the list is shorter; a tab with nothing leaves the focus on that tab, as an empty list does everywhere. */
static boolean list_detail_rows_tab_step(struct list_detail_kind const *kind, struct widget_instance *widget, boolean next)
{
	struct list_detail_state *state = kind->state;
	struct widget_instance *list = list_detail_list(kind, widget);
	struct widget_instance *chips = list_detail_tabs(kind, widget);
	short first = state->first, chosen = state->chosen;
	short tab, rows;

	if (!list || kind->tab_count < 2)
		return TRUE;
	kind->chips->group[0].selected = list_detail_tab(kind);
	tab = (short)((kind->chips->group[0].selected + (next ? 1 : kind->tab_count - 1)) % kind->tab_count);
	if (!halo_ui_chip_select(kind->chips, 0, tab))
		return TRUE;
	config_write(kind->tab_setting, kind->tab_values[tab]);
	rows = list_detail_rows(kind, list);
	state->count = kind->read();
	/* (the kind's read may have chosen an entry of its own: the place in the list is what is kept here) */
	state->chosen = (short)PIN(chosen, 0, MAX(0, state->count - 1));
	state->first = (short)PIN(first, MAX(0, state->chosen - (rows - 1)), MIN(state->chosen, MAX(0, state->count - rows)));
	list_detail_tabs_update(kind, list);
	if (state->count)
		list_detail_focus_row(kind, list, (short)(state->chosen - state->first));
	else if (chips)
		chip_row_enter(chips);
	ui_play_audio_feedback_sound(SOUND_FORWARD);
	return TRUE;
}

/* The first entry found takes the focus. The row takes it through its parents too, unless the player already moved to the
tabs: setting only the list's child leaves the panel the screen starts on (the detail) the real focus, which no Down leaves,
and list_detail_focus clears the row again. */
static void list_detail_first_focus(struct list_detail_kind const *kind, struct widget_instance *list)
{
	list_detail_focus_row(kind, list, 0);
	if (list->parent->focused_child != list_detail_tabs(kind, list))
		focus_chain(list->focused_child);
}

/* The window's rows: one shown for each entry it reaches, its cells filled by the kind. */
static void list_detail_rows_fill(struct list_detail_kind const *kind, struct widget_instance *list)
{
	struct widget_instance *row;

	for (row = list->child; row; row = row->next)
	{
		short index = list_detail_row_index(kind, row);

		if (index == NONE)
			continue;
		index = (short)(index + kind->state->first);
		row->visible = index < kind->state->count;
		if (row->visible)
			kind->row_fill(row, index);
	}
}

/* The list read again, with its window and its chosen entry kept inside it (the focused row's entry is the chosen one), and
the rows filled. */
static void list_detail_window_update(struct list_detail_kind const *kind, struct widget_instance *list)
{
	struct list_detail_state *state = kind->state;
	short focused = list_detail_row_index(kind, list->focused_child);
	short rows = list_detail_rows(kind, list);

	state->count = kind->read();
	state->first = (short)PIN(state->first, 0, MAX(0, state->count - rows));
	if (focused != NONE)
		state->chosen = (short)(state->first + focused);
	state->chosen = (short)PIN(state->chosen, 0, MAX(0, state->count - 1));
	list_detail_rows_fill(kind, list);
}

/* The one outline of the panel joined to a row of the window. `names` are the screen's outlines as the generator declares
them (menu_geometry.h): one for each of the window's `rows`, then the panel's alone, which shows for any other row (NONE). */
static void list_detail_joint_show(struct widget_instance *screen, char const *const *names, short rows, short row)
{
	short index;

	if (row < 0 || row >= rows)
		row = rows;
	for (index = 0; index <= rows; index++)
		visible_set(named(screen, names[index], 0), index == row);
}

/* Everything beside the rows, once they are filled: the detail panel and its joint to the chosen row, the bar, the tabs,
and the list's focus. */
static void list_detail_panels_update(struct list_detail_kind const *kind, struct widget_instance *list,
	wchar_t const *status)
{
	struct list_detail_state const *state = kind->state;

	list_detail_joint_show(screen_of(list), kind->joint_names, kind->row_count,
		state->chosen >= 0 && state->chosen < state->count ? (short)(state->chosen - state->first) : NONE);
	kind->detail(list, status);
	kind->bar(list);
	list_detail_tabs_update(kind, list);
	list_detail_focus(kind, list);
}

/* A new browsing session: nothing found, the window at the top, nothing chosen or hidden, no tab counted. */
static void list_detail_reset(struct list_detail_kind const *kind)
{
	memset(kind->state, 0, sizeof(*kind->state));
}

/* The entry this row of the kind's list shows, or NONE. */
static short list_detail_entry_index(struct list_detail_kind const *kind, struct widget_instance *row)
{
	short index = list_detail_row_index(kind, row);

	if (index == NONE)
		return NONE;
	index = (short)(index + kind->state->first);
	return index >= 0 && index < kind->state->count ? index : NONE;
}

/* Whether the kind draws this row of its list dimmed: the entry the row shows decides. */
static boolean list_detail_row_unavailable(struct list_detail_kind const *kind, struct widget_instance *row)
{
	short index = list_detail_entry_index(kind, row);

	return index != NONE && kind->row_unavailable(index);
}

/* Which entry this row of the kind's list shows, as the kind's number for it (0: none). */
static unsigned long list_detail_row_entry(struct list_detail_kind const *kind, struct widget_instance *row)
{
	short index = list_detail_entry_index(kind, row);

	return index != NONE ? kind->row_entry(index) : 0;
}

/* A on the widget, or a dialog's confirm: the kind opens the entry on the widget's row, else the chosen one. */
static boolean list_detail_open(struct list_detail_kind const *kind, struct widget_instance *widget, short controller,
	boolean *widget_deleted, boolean confirmed)
{
	return kind->open(widget, controller, list_detail_row_index(kind, widget), widget_deleted, confirmed);
}

/* Whether a child of the kind's list can take focus (once visible): its rows, its tabs and its detail panel, never a title
or a status line. */
static boolean list_detail_item_usable(struct list_detail_kind const *kind, struct widget_instance *child)
{
	return list_detail_row_index(kind, child) != NONE || chip_row_is(child) || meta_of(child)->panel == HALO_MENU_PANEL_DETAIL;
}

/* The screen opened: only the list's usable children take focus, and the focus goes where the kind's state says. */
static void list_detail_initialize(struct list_detail_kind const *kind, struct widget_instance *screen)
{
	struct widget_instance *list = named(screen, kind->list_name, 0);
	struct widget_instance *child;

	if (!list)
		return;
	for (child = list->child; child; child = child->next)
		child->disabled = !list_detail_item_usable(kind, child);
	list_detail_focus(kind, list);
}

/* Each frame: the list read again and its rows filled, the first entry found given the focus, the kind's own work, then
the panels with the kind's status line. */
static void list_detail_update(struct list_detail_kind const *kind, struct widget_instance *list)
{
	wchar_t status[ROW_TEXT_LENGTH * 2];
	struct list_detail_state *state = kind->state;

	list_detail_window_update(kind, list);
	/* (the first entry found takes the focus from the buttons, which had it while there were none) */
	if (state->count && !state->shown)
	{
		state->shown = TRUE;
		if (named(list, kind->row_names[0], 0))
		{
			list_detail_first_focus(kind, list);
			state->chosen = state->first;
		}
	}
	if (kind->tick)
		kind->tick(list);
	status[0] = 0;
	kind->status(status, NUMBEROF(status));
	status[NUMBEROF(status) - 1] = 0;
	list_detail_panels_update(kind, list, status);
}
/* probe-region-end: list_detail_component */

static struct list_detail_state browser_list;

static short browser_games_reread(void);
static void browser_row_fill(struct widget_instance *row, short index);
static boolean browser_row_blocked(short index);
static unsigned long browser_row_game(short index);
static void browser_c_detail_update(struct widget_instance *list, wchar_t const *status);
static void browser_bar_update(struct widget_instance *list);
static void lobby_browser_tick(struct widget_instance *list);
static void lobby_browser_status(wchar_t *text, short size);
static boolean lobby_browser_select(struct widget_instance *widget, short controller, short row,
	boolean *widget_deleted, boolean confirmed);

static char const *const browser_row_names[] = { MENU_BROWSER_ROWS };
static char const *const browser_joint_names[] = { MENU_BROWSER_JOINTS };
/* probe-region: browser_tabs */
static char const *const browser_tab_values[] = { MENU_BROWSER_FILTER_GAMES_VALUES };
/* probe-region-end: browser_tabs */

/* probe-region: list_detail_kinds */
static struct list_detail_kind const *list_detail_kind_of(struct widget_instance *widget);

/* A kind's tabs answer through the kind on their screen. */
static void list_detail_chip_chosen(struct widget_instance *row, int group, int tab)
{
	struct list_detail_kind const *kind = list_detail_kind_of(row);

	(void)group;
	if (kind)
		list_detail_tab_chosen(kind, row, tab);
}

static boolean list_detail_chip_content_focus(struct widget_instance *row, struct widget_instance *list)
{
	struct list_detail_kind const *kind = list_detail_kind_of(row);

	return kind && list_detail_content_focus(kind, list);
}

static struct chip_owner const list_detail_chip_owner = { list_detail_chip_chosen, list_detail_chip_content_focus };

/* (one group of the type tabs, all enabled, and FILTER) */
_Static_assert(NUMBEROF(browser_tab_values) <= LIST_DETAIL_MAXIMUM_TABS, "the browser has more tabs than a list holds");
static struct halo_ui_chip_row browser_chip_state =
	{ 1, { { NUMBEROF(browser_tab_values), 0, (1u << NUMBEROF(browser_tab_values)) - 1 } }, 1, 1u, -1, 0u };

/* the server browser (layout C) */
static struct list_detail_kind const browser_kind =
{
	.list_name = "join_game_items_list",
	.row_names = browser_row_names,
	.row_count = NUMBEROF(browser_row_names),
	.joint_names = browser_joint_names,
	.chips = &browser_chip_state,
	.chip_owner = &list_detail_chip_owner,
	.tab_setting = MENU_BROWSER_FILTER_GAMES_SETTING,
	.tab_values = browser_tab_values,
	.tab_count = NUMBEROF(browser_tab_values),
	.state = &browser_list,
	.read = browser_games_reread,
	.row_fill = browser_row_fill,
	.row_unavailable = browser_row_blocked,
	.row_entry = browser_row_game,
	.detail = browser_c_detail_update,
	.bar = browser_bar_update,
	.tick = lobby_browser_tick,
	.status = lobby_browser_status,
	.open = lobby_browser_select,
};

/* every list-and-detail screen */
static struct list_detail_kind const *const list_detail_kinds[] = { &browser_kind };

/* The kind whose list is on the widget's screen, else NULL: a screen holds at most one. */
static struct list_detail_kind const *list_detail_kind_of(struct widget_instance *widget)
{
	struct widget_instance *screen = widget ? screen_of(widget) : NULL;
	short index;

	for (index = 0; screen && index < (short)NUMBEROF(list_detail_kinds); index++)
		if (named(screen, list_detail_kinds[index]->list_name, 0))
			return list_detail_kinds[index];
	return NULL;
}

/* The kind whose list holds the widget as one of its declared rows, else NULL (cheap enough for every drawn widget: it
reads only the widget's parent, not the screen). */
static struct list_detail_kind const *list_detail_kind_row(struct widget_instance *widget)
{
	short index;

	for (index = 0; widget && widget->parent && index < (short)NUMBEROF(list_detail_kinds); index++)
		if (!strcmp(widget->parent->name, list_detail_kinds[index]->list_name) &&
			list_detail_row_index(list_detail_kinds[index], widget) != NONE)
			return list_detail_kinds[index];
	return NULL;
}

/* The events every list-detail screen's rows and detail panel send (the generator's list_detail_layout), for the kind of the
screen they are on: "port list detail detail left", "port list detail rows up" (down, left, right) and "port list detail rows
select" (A or START on a row: the kind opens that row's entry) */
#define LIST_DETAIL_EVENT "port list detail "

static boolean list_detail_event(struct widget_instance *widget, char const *event, short controller, boolean *widget_deleted)
{
	struct list_detail_kind const *kind = list_detail_kind_of(widget);

	if (!kind)
		return FALSE;
	if (!strcmp(event, "detail left"))
		return list_detail_detail_left(kind, widget);
	if (!strcmp(event, "rows up") || !strcmp(event, "rows down"))
		return list_detail_rows_navigation(kind, widget, !strcmp(event, "rows down"));
	if (!strcmp(event, "rows left") || !strcmp(event, "rows right"))
		return list_detail_rows_tab_step(kind, widget, !strcmp(event, "rows right"));
	if (!strcmp(event, "rows select"))
		return list_detail_open(kind, widget, controller, widget_deleted, FALSE);
	return FALSE;
}
/* probe-region-end: list_detail_kinds */

/* a bar of buttons' focus, off one hidden: on its first one shown */
static void focus_off_hidden(struct widget_instance *bar)
{
	struct widget_instance *button;

	for (button = bar && bar->focused_child && !bar->focused_child->visible ? bar->child : NULL; button;
		button = button->next)
	{
		if (button->visible)
		{
			focus_child(bar, button);
			break;
		}
	}
}

/* probe-region: map tabs */
static struct halo_ui_chip_row map_tabs;
/* whether this visit's row has started (map_tabs_start), and the multiplayer map used last it starts from */
static boolean map_tabs_started;
static short map_tabs_last_used;

/* a new visit: the row starts again on its first update */
static void map_tabs_restart(short last_used)
{
	map_tabs_started = FALSE;
	map_tabs_last_used = last_used;
}

/* (the map lists' kinds are the chip row's family and source, in halo_map_tabs_kind's order) */
typedef char map_tabs_kind_order[MAP_KIND_SINGLEPLAYER == 0 && MAP_KIND_MULTIPLAYER == 1 &&
	MAP_KIND_CUSTOM_SINGLEPLAYER == 2 && MAP_KIND_CUSTOM_MULTIPLAYER == 3 ? 1 : -1];

/* the chip row over the Map screen's strip, else NULL */
static struct widget_instance *map_tabs_row(struct widget_instance *list)
{
	return map_grid(list) ? chip_row_above(screen_of(list), list) : NULL;
}

static struct halo_map_tabs_context map_tabs_context(void)
{
	return halo_map_tabs_entry_context(map_list.entry, custom_edition_maps_count(TRUE), custom_edition_maps_count(FALSE),
		map_list.hosted_campaign);
}

/* the choice remembered for the next visit, where the entry remembers it (a host's CREATE: halo_map_tabs_remembers) */
static void map_tabs_remember(void)
{
	if (!halo_map_tabs_remembers(map_list.entry))
		return;
	config_write("game.map_family", halo_map_tabs_name(HALO_MAP_TABS_FAMILY, map_tabs.group[HALO_MAP_TABS_FAMILY].selected));
	config_write("game.map_source", halo_map_tabs_name(HALO_MAP_TABS_SOURCE, map_tabs.group[HALO_MAP_TABS_SOURCE].selected));
}

/* a scenario's name without its path */
static char const *scenario_name(char const *path)
{
	char const *name = strrchr(path, '\\');
	char const *slash = strrchr(path, '/');

	if (slash && (!name || slash > name))
		name = slash;
	return name ? name + 1 : path;
}

/* the campaign level whose scenario a path or name is (a network co-op
game's map), else NONE */
static short campaign_level_of(char const *map_name)
{
	short level;

	/* (a Custom Edition map, custom_maps\a30, is never one) */
	if (custom_edition_level_name(map_name))
		return NONE;
	for (level = 0; level < NUMBER_OF_SINGLE_PLAYER_LEVELS; level++)
	{
		if (!_stricmp(scenario_name(main_get_solo_level_name(level)), scenario_name(map_name)))
			return level;
	}
	return NONE;
}


/* The entry of a kind whose map this is, else NONE. A Custom Edition map (a custom_maps\ level name) is told by its
display index, a stock one by its scenario name (a game's map is a path or just a name, as lobby_map_show reads it),
and a map of one source is never an entry of the other's kinds: the custom a10 is not the stock a10. */
static short map_kind_entry_of(short kind, char const *const *names, char const *map_name)
{
	boolean custom = map_name && custom_edition_level_name(map_name);
	short entry, count = map_kind_count(kind, map_list.map_count);

	if (!map_name || !*map_name || custom != (kind == MAP_KIND_CUSTOM_SINGLEPLAYER || kind == MAP_KIND_CUSTOM_MULTIPLAYER))
		return NONE;
	if (kind == MAP_KIND_SINGLEPLAYER)
		return campaign_level_of(map_name);
	for (entry = 0; entry < count; entry++)
	{
		if (custom ? custom_edition_maps_display_index(map_name) == map_kind_display_index(kind, entry) :
			!_stricmp(scenario_name(names[entry]), scenario_name(map_name)))
			return entry;
	}
	return NONE;
}

/* "mp level list initialize" with the chip row: the tabs of the map this machine hosts, its family and source, when it
hosts one; else the remembered tabs where the entry remembers them; else the entry's own (halo_map_tabs_start). The
strip starts on the hosted map if it is one of the kind's, else on the multiplayer map used last if it is, else on the
first. */
static void map_tabs_start(struct widget_instance *list, char const *const *names, short last_used)
{
	struct halo_map_tabs_context context = map_tabs_context();
	void *server = global_network_game_server_get();
	struct network_game *game = server ? network_game_server_get_game(server) : NULL;
	char const *hosted = game && game->map.name[0] ? game->map.name : NULL;
	short entry = NONE;
	boolean remembered = halo_map_tabs_remembers(map_list.entry);
	int family = remembered ? halo_map_tabs_parse(HALO_MAP_TABS_FAMILY, config_string("game.map_family")) : -1;
	int source = remembered ? halo_map_tabs_parse(HALO_MAP_TABS_SOURCE, config_string("game.map_source")) : -1;

	if (hosted)
	{
		family = map_list.hosted_campaign ? HALO_MAP_TABS_CAMPAIGN : HALO_MAP_TABS_MULTIPLAYER;
		source = custom_edition_level_name(hosted) ? HALO_MAP_TABS_CUSTOM : HALO_MAP_TABS_ORIGINAL;
	}
	halo_map_tabs_start(&map_tabs, &context, family, source);
	map_list.kind = (short)halo_map_tabs_kind(&map_tabs);
	if (hosted)
		entry = map_kind_entry_of(map_list.kind, names, hosted);
	if (entry == NONE && last_used >= 0 && last_used < map_list.map_count)
		entry = map_kind_entry_of(map_list.kind, names, names[last_used]);
	map_open(list, entry == NONE ? 0 : entry);
}

static void map_tabs_chosen(struct widget_instance *row, int group, int tab);
static boolean map_tabs_content_focus(struct widget_instance *row, struct widget_instance *list);
static struct chip_owner const map_tabs_owner = { map_tabs_chosen, map_tabs_content_focus };

/* each frame: the row's tabs from what can be chosen now (a rescan, or the game no longer hosted, may have moved a
selection), drawn; the kind they choose */
static short map_tabs_update(struct widget_instance *list, struct widget_instance *row)
{
	struct halo_map_tabs_context context = map_tabs_context();

	if (!map_tabs_started)
	{
		char const *const *names;

		ui_widget_port_multiplayer_maps(&names, NULL);
		map_tabs_started = TRUE;
		map_tabs_start(list, names, map_tabs_last_used);
	}
	halo_map_tabs_apply(&map_tabs, &context);
	chip_row_update(row, &map_tabs, &map_tabs_owner, NULL);
	return (short)halo_map_tabs_kind(&map_tabs);
}

/* A on a tab: its kind's maps from the first (the difficulty step, if it was open, closes), the focus kept on the
row, and the choice remembered */
static void map_tabs_chosen(struct widget_instance *row, int group, int tab)
{
	struct halo_map_tabs_context context = map_tabs_context();
	struct widget_instance *list = widget_with_tag(screen_of(row), meta_of(row)->chip_row);

	(void)group;
	(void)tab;
	halo_map_tabs_apply(&map_tabs, &context);
	map_tabs_remember();
	if (!list)
		return;
	map_list.kind = (short)halo_map_tabs_kind(&map_tabs);
	map_open(list, 0);
	chip_row_enter(row);
}

/* Down from the row: the map chosen; nothing when the strip has no
maps */
static boolean map_tabs_content_focus(struct widget_instance *row, struct widget_instance *list)
{
	(void)row;
	if (!halo_ui_grid_holds_focus(map_entry_count()))
		return FALSE;
	map_grid_focus_list(list);
	map_grid_reveal();
	return TRUE;
}

/* Up off the list's top: onto the chip row (passed over when it has nothing to choose: FALSE) */
static boolean map_list_up_out(struct widget_instance *list)
{
	return chip_row_up(list);
}

/* the focus off a strip with no maps: onto the chip row, or when the row has nothing to choose either, held on its
selected tab (it has to be somewhere) */
static void map_list_focus_off_empty(struct widget_instance *list)
{
	if (!map_list_up_out(list))
		chip_row_hold(map_tabs_row(list));
}

/* a map chosen with the chip row: it is of the family the chip says (the list holds that family alone; the map, not
the chip, decides whether the hosted game is co-op), and the choice is remembered */
static void map_tabs_map_chosen(short kind, short entry)
{
	boolean campaign = kind == MAP_KIND_SINGLEPLAYER || (kind != MAP_KIND_MULTIPLAYER &&
		custom_edition_maps_level_campaign(custom_map_level_name(kind, entry)));

	if (!halo_map_tabs_family_agrees(&map_tabs, campaign))
		platform_log("menus: the map chosen on the Map screen is not of the family its chip row says (kind %d, entry %d)",
			kind, entry);
	map_tabs_remember();
}
/* probe-region-end: map tabs */
/* probe-region: browser panels */
/* the screen's panel of a role (halo_menu_meta.h's panel=), else NULL */
static struct widget_instance *panel_of(struct widget_instance *widget, enum halo_menu_panel role)
{
	struct widget_instance *child, *found;

	for (child = widget ? widget->child : NULL; child; child = child->next)
	{
		if (meta_of(child)->panel == role)
			return child;
		found = panel_of(child, role);
		if (found)
			return found;
	}
	return NULL;
}

/* probe-region-end: browser panels */

/* ui_widget_port_open replaces the browser. Keep its selection and browsing
session until the warning returns through the normal widget history. */
static struct
{
	boolean active, opening, returning;
	short mode, controller;
	struct p2p_listing game;
	byte key_id[8], xnaddr[12];
} browser_join_big;

struct widget_instance *ui_widget_port_active_screen(short local_player_index);

static boolean browser_join_big_ask(struct widget_instance *widget, short controller,
	struct p2p_listing const *listing, struct advertised_game const *game, boolean *widget_deleted)
{
	boolean opened;

	browser_join_big.active = browser_join_big.opening = TRUE;
	browser_join_big.mode = multiplayer.mode;
	browser_join_big.controller = controller;
	if (listing)
		browser_join_big.game = *listing;
	if (game)
	{
		csmemcpy(browser_join_big.key_id, game->key_id, sizeof(browser_join_big.key_id));
		csmemcpy(browser_join_big.xnaddr, game->xnaddr, sizeof(browser_join_big.xnaddr));
	}
	opened = ui_widget_port_open(widget, JOIN_BIG_NAME, widget_deleted);
	browser_join_big.opening = FALSE;
	if (!opened)
		browser_join_big.active = FALSE;
	return opened;
}

/* the server browser's sorts (network.browser_sort) */
enum
{
	_browser_sort_players = MENU_BROWSER_FILTER_SORT_PLAYERS,
	_browser_sort_name = MENU_BROWSER_FILTER_SORT_NAME,
	_browser_sort_map = MENU_BROWSER_FILTER_SORT_MAP,
	_browser_sort_game = MENU_BROWSER_FILTER_SORT_GAME,
	NUMBER_OF_BROWSER_SORTS
};

/* (each sort's setting value: menu_filters.h) */
static char const *const browser_sort_values[] = { MENU_BROWSER_FILTER_SORT_VALUES };
_Static_assert(NUMBEROF(browser_sort_values) == NUMBER_OF_BROWSER_SORTS, "a sort for every value of the SORT BY row");

/* FILTERS was opened from the server browser, which keeps browsing until it comes back (its list is not
cleared: lobby_browser_end) */
static boolean browser_filters_returning;


/* the chips' focus (back from the filters screen) */
static void browser_filters_focus(struct widget_instance *list)
{
	if (list && list_detail_tabs(&browser_kind, list))
		focus_chain(list_detail_tabs(&browser_kind, list));
}

/* (the server browser's: below) */
static void lobby_browser_begin(void);

/* "gamespy screen init": the mode's title and parts; the games' client */
static boolean browser_initialize(struct widget_instance *screen, struct event_record *event,
	boolean *widget_deleted)
{
	/* (the disc's mode titles this screen no longer shows: it is only the server browser) */
	char const *const retired_titles[] = { "header_internet", "header_lan", "header_direct_link" };
	char const *const unused[] = { "op_browser_mode", "join_game_button_update" };
	short index;

	server_browser_initialize(screen);
	for (index = 0; index < NUMBEROF(retired_titles); index++)
		visible_set(named(screen, retired_titles[index], 0), FALSE);
	visible_set(named(screen, "header_server_browser", 0), TRUE);
	for (index = 0; index < NUMBEROF(unused); index++)
		visible_set(named(screen, unused[index], 0), FALSE);
	list_detail_initialize(&browser_kind, screen);
	if (named(screen, "button_refresh_create_inter", 0))
		focus_chain(named(screen, "button_refresh_create_inter", 0));
	/* (back from FILTERS: the same browsing session, its list kept, and the focus on FILTERS again) */
	if (browser_filters_returning)
	{
		browser_filters_returning = FALSE;
		browser_filters_focus(named(screen, browser_kind.list_name, 0));
		return ui_widget_port_browse(screen, event, widget_deleted);
	}
	if (!browser_join_big.returning)
		browser_join_big.active = FALSE;
	/* (the server browser's games are internet play's listings; joining
	one reaches its host, whose game the client then finds as Direct Link's) */
	if (!browser_join_big.returning)
		lobby_browser_begin();
	return ui_widget_port_browse(screen, event, widget_deleted);
}

/* a game's type as the browsers and lobby show it: its engine's name, or
CO-OP for one with none (network co-op: ui_widget_port_cooperative_level_choose) */
static wchar_t const *game_type_name(long engine_type)
{
	return engine_type == 0 ? L"CO-OP" : engine_names[PIN(engine_type, 0, 5)];
}

static unsigned advertised_kind(struct advertised_game *game)
{
	if (prejoin_fake_game(game))
		return 0;
	return network_game_client_advertised_game_kind(global_network_game_client_get(), game);
}

/* The advertised kind is independent of the base engine: Hardcore CTF
still uses the CTF engine; Gun Game still uses Slayer. */
static void game_kind_type_text(unsigned kind, long engine_type, wchar_t *text, short size)
{
	if (kind & 0x80 && !(kind & 0x7C))
	{
		if (kind & 3)
			usnprintf(text, size - 1, L"HC %hs", halo_network_kind_label(kind & 3));
		else
			usnprintf(text, size - 1, L"HC %s", game_type_name(engine_type));
	}
	else if (kind)
		usnprintf(text, size - 1, L"%hs", halo_network_kind_label(kind));
	else
		usnprintf(text, size - 1, L"%s", game_type_name(engine_type));
	text[size - 1] = 0;
}

static void advertised_game_type_text(struct advertised_game *game, wchar_t *text, short size)
{
	game_kind_type_text(advertised_kind(game), game->engine_type, text, size);
}

/* a map's name as the menus show it (a campaign level's too, hosted as
network co-op; its scenario's name, if not one of theirs), from its
scenario's path or name */
static void map_display_name(char const *map_name, wchar_t *text)
{
	char const *const *names;
	short index;
	short count = xbox_multiplayer_map_count(ui_widget_port_multiplayer_maps(&names, NULL));

	/* (a Custom Edition map's, if this machine has it: custom_edition_maps.c) */
	if (custom_edition_level_name(map_name))
	{
		short display_index = custom_edition_maps_display_index(map_name);
		wchar_t const *name = display_index != NONE ? custom_edition_maps_name(display_index) : NULL;

		if (name)
		{
			ustrncpy(text, name, ROW_TEXT_LENGTH - 1);
			text[ROW_TEXT_LENGTH - 1] = 0;
			return;
		}
		map_name = scenario_name(map_name);
		count = 0;
	}
	for (index = 0; index < count; index++)
	{
		if (!_stricmp(scenario_name(names[index]), scenario_name(map_name)))
		{
			string_get("pc\\xbox\\main_menu\\mp_map_list", index, text);
			return;
		}
	}
	if ((index = campaign_level_of(map_name)) != NONE)
	{
		string_get("pc\\xbox\\main_menu\\map_list", index, text);
		return;
	}
	for (index = 0; map_name[index] && index < ROW_TEXT_LENGTH - 1; index++)
		text[index] = (wchar_t)(unsigned char)map_name[index];
	text[index] = 0;
}

/* ---- Join Game > Server Browser: internet play's public games (their
hosts' listings, p2p_lobby.c). Joining one joins its invite (as Direct
Link's PASTE LINK); once its host is reached its game is among the client's,
and an A press (posted) joins it, or shows its lobby if under way */

#define LOBBY_BROWSER_GAMES 896
/* milliseconds: a host not reached in this long is given up (p2p's own
wait is longer) */
#define LOBBY_BROWSER_JOIN_TIMEOUT 30000
/* how long the browser looks before it says it found none, and shows a
join that failed */
#define LOBBY_BROWSER_LOOK_TIME 6000

static struct
{
	struct p2p_listing games[LOBBY_BROWSER_GAMES];
	unsigned long begin_time;
	/* a game being joined: its host, its name, since when, the controller
	that asked; ready: its game reached (the A press posted) */
	boolean joining, ready;
	/* the game being joined came from Delta's list: a failure to reach it is not marked on its host's
	identifier, which a listing of Delta's can name for any host */
	boolean from_delta;
	unsigned char identifier[6];
	char name[P2P_LISTING_NAME_SIZE + 1];
	/* its players, as Delta's list names them (roster_count 0: none known) */
	short roster_count;
	struct p2p_roster_player roster[P2P_LISTING_MAXIMUM_ROSTER];
	unsigned long join_time;
	short controller;
	/* when the press was posted (again if it was lost) */
	unsigned long ready_time;
	/* the last that failed, and when */
	char failed_name[P2P_LISTING_NAME_SIZE + 1];
	boolean failed_nat_strict;
	/* a game with a password chosen: the password screen's (its own copy:
	the rows' are read again each frame), and a join it began, which the
	browser takes up again as it comes back */
	struct p2p_listing password_game;
	boolean password_joined;
} lobby_browser;

static boolean browser_listing_blocked(struct p2p_listing const *game);

static boolean browser_row_blocked(short index)
{
	return browser_listing_blocked(&lobby_browser.games[index]);
}

/* the game, by its host's identifier and its name */
static unsigned long browser_row_game(short index)
{
	struct p2p_listing const *game = &lobby_browser.games[index];
	unsigned long key = 2166136261UL;
	char const *name;
	int byte;

	for (byte = 0; byte < (int)sizeof(game->identifier); byte++)
		key = (key ^ game->identifier[byte]) * 16777619UL;
	for (name = game->name; *name; name++)
		key = (key ^ (unsigned char)*name) * 16777619UL;
	return key;
}

/* Called by ui_widget.c for a row's text: whether the row is drawn dimmed. Unavailable rows stay focusable, so a
list-and-detail row keeps its reason (another version, a mode this device cannot play) in the detail panel. */
boolean ui_widget_port_row_unavailable(struct widget_instance *widget)
{
	for (; widget; widget = widget->parent)
	{
		struct list_detail_kind const *kind = list_detail_kind_row(widget);

		if (menu_row_disabled(widget))
			return TRUE;
		if (kind)
			return list_detail_row_unavailable(kind, widget);
	}
	return FALSE;
}

/* Called by ui_widget.c for a tap or a click on a list row: whether it is a list-and-detail kind's row, which a first
tap selects (the detail panel shows its entry) and a tap on the selected row opens. */
boolean ui_widget_port_selection_row(struct widget_instance *widget)
{
	return list_detail_kind_row(widget) != NULL;
}

/* Called by ui_widget.c when a finger comes down on such a row and when it lifts: which entry the row shows (0: none).
The rows stay while the entries are read and sorted again, so the row alone does not say which game a tap is for. */
unsigned long ui_widget_port_selection_entry(struct widget_instance *widget)
{
	struct list_detail_kind const *kind = list_detail_kind_row(widget);

	return kind ? list_detail_row_entry(kind, widget) : 0;
}

static void lobby_browser_begin(void)
{
	list_detail_reset(&browser_kind);
	/* (going on with the join the password screen began) */
	lobby_browser.joining = lobby_browser.password_joined;
	lobby_browser.ready = FALSE;
	lobby_browser.password_joined = FALSE;
	lobby_browser.begin_time = system_milliseconds();
	p2p_lobby_browse(TRUE);
}

/* "gamespy screen dispose" */
static void lobby_browser_end(void)
{
	if (browser_join_big.opening || browser_filters_returning)
		return;
	browser_join_big.active = FALSE;
	lobby_browser.joining = lobby_browser.ready = FALSE;
	p2p_lobby_browse(FALSE);
}

static void text_to_wide(char const *text, wchar_t *wide, short size)
{
	short index;

	for (index = 0; text[index] && index < size - 1; index++)
		wide[index] = (wchar_t)(unsigned char)text[index];
	wide[index] = 0;
}

/* the games whose names are valid, as a host keeps the names of the
machines and players that join it (network_game_server_clean_name): each
name cleaned (player_name_clean), and a game whose name has nothing left
that names it left out; and the games on a map this machine cannot play
left out: a Custom Edition map's unless network.custom_maps is on and
custom_maps has a map of its name or network.map_download is on, a map
pack's always. Returns how many are left */
static short lobby_browser_valid_games(struct p2p_listing *games, short count)
{
	/* (a game on a map this build does not play is not shown: p2p_listing_map_shown) */
	boolean custom = config_boolean("network.custom_maps");
	boolean downloads = config_boolean("network.map_download");
	short read;
	short written = 0;

	for (read = 0; read < count; read++)
	{
		wchar_t name[P2P_LISTING_NAME_SIZE + 1];
		short index;

		if (!p2p_listing_map_shown(&games[read], custom,
			custom && p2p_listing_map_kind(&games[read]) == P2P_MAP_CUSTOM && custom_edition_maps_have(games[read].map),
			downloads))
		{
			continue;
		}
		text_to_wide(games[read].name, name, NUMBEROF(name));
		if (!player_name_clean(name, NUMBEROF(name)))
			continue;
		/* (ASCII still: the listing's names are) */
		for (index = 0; name[index]; index++)
			games[read].name[index] = (char)name[index];
		games[read].name[index] = 0;
		if (written != read)
			games[written] = games[read];
		written++;
	}
	return written;
}

/* ---- the server browser's sort and filters (network.browser_*: the FILTERS screen) */

static short browser_sort(void)
{
	char const *value = config_string(MENU_BROWSER_FILTER_SORT_SETTING);
	short index;

	for (index = 0; value && index < NUMBER_OF_BROWSER_SORTS; index++)
	{
		if (!strcmp(value, browser_sort_values[index]))
			return index;
	}
	return _browser_sort_players;
}

/* a listing's type as its row and its detail panel name it, and its sort key: a kind this build does not play is
named by the kind, whatever its host called the variant ("Team Slayer" on a Gun Game still reads Gun Game); any other
game by the host's own gametype name ("Ranked TS") */
static void browser_listing_type_text(struct p2p_listing const *game, wchar_t *text, short size)
{
	if (game->kind)
		usnprintf(text, size - 1, L"%hs", halo_network_kind_title(game->kind));
	else
		text_to_wide(game->gametype, text, size);
}

/* whether a listing is co-op (a campaign level's game, whose engine is none) */
static boolean browser_listing_cooperative(struct p2p_listing const *game)
{
	return game->engine_type == 0;
}

/* Whether a join is under way: the browser's own first stage (the game's host being reached, which names the game
the lines below mark) or the network client's, which is no longer idle once it has started one (the state
network_game_client_can_initiate_join reads). What the panel and rows show, and what a second press does, follow this
one answer, so a join started elsewhere (an invite, Direct IP) is as busy as one started here. */
static boolean browser_client_join_under_way(void)
{
	void *client = global_network_game_client_get();
	short state_data;

	return client && network_game_client_get_state(client, &state_data) != _client_state_searching;
}

static boolean browser_join_under_way(void)
{
	return lobby_browser.joining || browser_client_join_under_way();
}

/* (ui_widget_event_handler_functions.c's main menu) whether an internet join
the player asked for still waits on its host's game (an invite, a join code,
a browser JOIN GAME): the host it joins keeps its tunnel when the other games
the player left close theirs */
boolean menu_internet_join_waiting(void)
{
	return multiplayer.invite_pending || multiplayer.invite_jump || lobby_browser.joining || p2p_join_under_way();
}

/* Why a listing cannot be joined (the one answer the JOIN GAME action, the detail panel's line, the dialog a
refused join opens and the list's order all take), or none. The enum is the ranking, most incompatible first, and
a listing shows only the first reason that holds: a network version this build cannot join (nothing about the game
can be trusted), a kind of game it does not play, internet play off, a join that failed this run, a game full or
starting. Each reason is tested from the listing's own facts (its version, its kind). */
enum
{
	_browser_join_ok,
	_browser_join_version,
	_browser_join_kind,
	_browser_join_offline,
	_browser_join_failed,
	_browser_join_full,
};

static short browser_join_block(struct p2p_listing const *game)
{
	if (game->network_version > 0 && !halo_network_joinable(game->network_version))
		return _browser_join_version;
	if (halo_network_kind_reason(game->kind))
		return _browser_join_kind;
	if (!config_boolean("network.online"))
		return _browser_join_offline;
	if (game->failed)
		return _browser_join_failed;
	return game->open ? _browser_join_ok : _browser_join_full;
}

/* a listing this build cannot play at all (its version or its kind), which the list shows gray */
static boolean browser_listing_blocked(struct p2p_listing const *game)
{
	short block = browser_join_block(game);

	return block == _browser_join_version || block == _browser_join_kind;
}

/* the reason in words */
static void browser_join_block_text(struct p2p_listing const *game, short block, wchar_t *text, short size)
{
	text[0] = 0;
	switch (block)
	{
	case _browser_join_kind:
		code_text_show(halo_network_kind_reason(game->kind), text, size);
		break;
	case _browser_join_version:
		usnprintf(text, size - 1, L"Not compatible with this network version.");
		break;
	case _browser_join_offline:
		usnprintf(text, size - 1, L"Turn on Internet play in Settings.");
		break;
	case _browser_join_failed:
		usnprintf(text, size - 1, L"Couldn't reach this game.");
		break;
	case _browser_join_full:
		usnprintf(text, size - 1, L"This game is full or starting.");
		break;
	default:
		break;
	}
}

/* (the list's order and the unavailable filter care only about what the listing itself is, not the setting or
the player count) */
static boolean browser_listing_can_join(struct p2p_listing const *game)
{
	short block = browser_join_block(game);

	return block == _browser_join_ok || block == _browser_join_offline || block == _browser_join_full;
}

static boolean browser_listing_other_filters(struct p2p_listing const *game)
{
	if (!config_boolean(MENU_BROWSER_FILTER_FULL_SETTING) &&
		(!game->open || (game->maximum_player_count && game->player_count >= game->maximum_player_count)))
		return FALSE;
	if (!config_boolean(MENU_BROWSER_FILTER_LOCKED_SETTING) && game->locked)
		return FALSE;
	if (!config_boolean(MENU_BROWSER_FILTER_UNJOINABLE_SETTING) && !browser_listing_can_join(game))
		return FALSE;
	return TRUE;
}

/* whether the selected type chip (All, Multiplayer, Co-op) includes the game */
static boolean browser_listing_in_chip(struct p2p_listing const *game)
{
	char const *games = config_string(MENU_BROWSER_FILTER_GAMES_SETTING);

	return (!games || strcmp(games, browser_tab_values[MENU_BROWSER_FILTER_GAMES_COOP]) || browser_listing_cooperative(game)) &&
		(!games || strcmp(games, browser_tab_values[MENU_BROWSER_FILTER_GAMES_MULTIPLAYER]) ||
			!browser_listing_cooperative(game));
}

static boolean browser_listing_shown(struct p2p_listing const *game)
{
	return browser_listing_other_filters(game) && browser_listing_in_chip(game);
}

static void map_display_name(char const *map_name, wchar_t *text);

#define BROWSER_SORT_KEY_LENGTH 48
static struct
{
	short order[LOBBY_BROWSER_GAMES];
	wchar_t keys[LOBBY_BROWSER_GAMES][BROWSER_SORT_KEY_LENGTH];
	struct p2p_listing const *games;
	short sort;
	struct p2p_listing sorted[LOBBY_BROWSER_GAMES];
} browser_sorting;

static int browser_key_compare(wchar_t const *a, wchar_t const *b)
{
	for (;; a++, b++)
	{
		wchar_t x = *a >= L'a' && *a <= L'z' ? *a - 32 : *a;
		wchar_t y = *b >= L'a' && *b <= L'z' ? *b - 32 : *b;

		if (x != y || !x)
			return (int)x - (int)y;
	}
}

/* Games this build can join come first in every order; ties keep the list's own order (p2p_lobby_games). */
static int browser_order_compare(void const *first, void const *second)
{
	short a = *(short const *)first, b = *(short const *)second;
	struct p2p_listing const *x = &browser_sorting.games[a], *y = &browser_sorting.games[b];
	int difference = browser_listing_can_join(y) - browser_listing_can_join(x);

	if (!difference)
	{
		difference = browser_sorting.sort == _browser_sort_players ? y->player_count - x->player_count :
			browser_key_compare(browser_sorting.keys[a], browser_sorting.keys[b]);
	}
	return difference ? difference : a - b;
}

/* the games filtered, then sorted; returns how many are shown, and how many of the selected chip's games the
other filters hid */
static short browser_filter_and_sort(struct p2p_listing *games, short count, short *hidden)
{
	short read, written = 0, in_chip = 0;

	memset(browser_list.tab_counts, 0, sizeof(browser_list.tab_counts));
	for (read = 0; read < count; read++)
	{
		if (browser_listing_other_filters(&games[read]))
		{
			browser_list.tab_counts[MENU_BROWSER_FILTER_GAMES_ALL]++;
			browser_list.tab_counts[browser_listing_cooperative(&games[read]) ? MENU_BROWSER_FILTER_GAMES_COOP
				: MENU_BROWSER_FILTER_GAMES_MULTIPLAYER]++;
		}
		if (browser_listing_in_chip(&games[read]))
			in_chip++;
		if (!browser_listing_shown(&games[read]))
			continue;
		if (written != read)
			games[written] = games[read];
		written++;
	}
	*hidden = (short)(in_chip - written);
	browser_sorting.games = games;
	browser_sorting.sort = browser_sort();
	for (read = 0; read < written; read++)
	{
		wchar_t *key = browser_sorting.keys[read];

		browser_sorting.order[read] = read;
		if (browser_sorting.sort == _browser_sort_name)
			text_to_wide(games[read].name, key, BROWSER_SORT_KEY_LENGTH);
		else if (browser_sorting.sort == _browser_sort_map)
		{
			wchar_t name[ROW_TEXT_LENGTH];

			map_display_name(games[read].map, name);
			ustrncpy(key, name, BROWSER_SORT_KEY_LENGTH - 1);
			key[BROWSER_SORT_KEY_LENGTH - 1] = 0;
		}
		else if (browser_sorting.sort == _browser_sort_game)
			game_kind_type_text(games[read].kind, games[read].engine_type, key, BROWSER_SORT_KEY_LENGTH);
	}
	qsort(browser_sorting.order, (size_t)written, sizeof(browser_sorting.order[0]), browser_order_compare);
	for (read = 0; read < written; read++)
		browser_sorting.sorted[read] = games[browser_sorting.order[read]];
	memcpy(games, browser_sorting.sorted, (size_t)written * sizeof(*games));
	return written;
}

/* the Delta List rosters two fake games carry, so the pre-join lobby can be screenshot with known players */
static struct p2p_roster_player const browser_fake_free_for_all[] = {
	{ -1, "Toasted" }, { -1, "Kestrel" }, { -1, "Mongoose" }, { -1, "Halcyon" }, { -1, "Brightwing" },
	{ -1, "Sgt Johnson" }, { -1, "Noble Six" }, { -1, "Wraithbane" }, { -1, "Foehammer" },
};
static struct p2p_roster_player const browser_fake_teams[] = {
	{ 0, "Beaver" }, { 1, "Creekside" }, { 0, "Kingpin" },
};

/* debug.browser_fake_games: a fixed list in place of the live one, so the browser's sort, filters and empty
result can be screenshot the same each time. Development builds only (host_development_hooks). */
static short browser_fake_games(struct p2p_listing *games)
{
	static struct
	{
		char const *name, *gametype, *region;
		unsigned char players, maximum, engine, open, locked, dedicated, master;
		short version;
		unsigned char kind;
		/* (a map by name in place of the stock one its place gives) */
		char const *map;
		/* (the Delta List's roster, when the game has one) */
		struct p2p_roster_player const *roster;
		unsigned char roster_count;
	} const fakes[] = {
		{ "Spartan Wars", "Ranked TS", "na-east", 13, 128, 2, 1, 0, 1, 1, 0 },
		{ "24/7 Campaign", "Co-op", "", 16, 16, 0, 1, 1, 0, 0, 0 },
		{ "Dungeon Soup", "Co-op", "", 4, 16, 0, 1, 1, 0, 0, 0 },
		{ "MLG TS 2v2 US4", "MLG 2v2", "na-east", 4, 4, 2, 0, 0, 1, 1, 0 },
		{ "MLG TS 2v2 US1", "MLG 2v2", "na-east", 0, 4, 2, 1, 0, 1, 1, 0 },
		{ "OpenCE CTF", "CTF", "eu", 6, 127, 1, 1, 0, 1, 1, 0 },
		{ "OpenCE Mix", "Oddball", "eu", 2, 127, 3, 1, 0, 1, 1, 0 },
		{ "Friday Nights", "Slayer", "", 7, 16, 2, 1, 1, 0, 0, 0 },
		{ "Toasted's Curse", "Slayer", "na-west", 9, 12, 2, 1, 0, 0, 0, 0, 0, NULL,
			browser_fake_free_for_all, NUMBEROF(browser_fake_free_for_all) },
		{ "Urdatorn Hejlaa", "Slayer", "", 1, 16, 2, 1, 1, 0, 0, 0 },
		{ "Beaver Kings", "King", "", 3, 8, 4, 1, 0, 0, 0, 0, 0, NULL,
			browser_fake_teams, NUMBEROF(browser_fake_teams) },
		{ "Halo Night v42", "Slayer", "", 5, 16, 2, 1, 0, 0, 0, 42 },
		{ "Autumn Co-op", "Co-op", "", 4, 4, 0, 1, 0, 0, 0, 0 },
		{ "Race Day", "Race", "eu", 0, 16, 5, 1, 0, 1, 1, 0 },
		/* (last, so the others keep their stock maps: a kind this build does not play, on a version it joins) */
		{ "!! [AU] GUN GAM", "Team Slayer", "au", 6, 16, 2, 1, 0, 0, 0, 0, 3 },
		/* (a map this machine has no picture of, stock or rendered: the detail box shows the unknown map's frame,
		a frame the menus place inside the box, halo_menu_frame.h) */
		{ "Lost Map Lounge", "Slayer", "", 3, 16, 2, 1, 0, 0, 0, 0, 0, "lost_map_lounge" },
	};
	int stock_count;
	struct stock_map const *stock = stock_maps(&stock_count);
	short index;

	for (index = 0; index < (short)NUMBEROF(fakes); index++)
	{
		struct p2p_listing *fake = &games[index];

		memset(fake, 0, sizeof(*fake));
		fake->identifier[0] = 0xFA;
		fake->identifier[5] = (unsigned char)(index + 1);
		snprintf(fake->name, sizeof(fake->name), "%s", fakes[index].name);
		/* (a stock map, by place in the stock table, which the fake list does not write out again) */
		snprintf(fake->map, sizeof(fake->map), "%s",
			fakes[index].map ? fakes[index].map : stock[1 + (index * 5) % (stock_count - 1)].file);
		snprintf(fake->gametype, sizeof(fake->gametype), "%s", fakes[index].gametype);
		snprintf(fake->region, sizeof(fake->region), "%s", fakes[index].region);
		fake->player_count = fakes[index].players;
		fake->maximum_player_count = fakes[index].maximum;
		fake->engine_type = fakes[index].engine;
		fake->open = fakes[index].open;
		fake->locked = fakes[index].locked;
		fake->dedicated = fakes[index].dedicated;
		fake->from_master = fakes[index].master;
		fake->network_version = fakes[index].version ? fakes[index].version : HALO_PORT_NETWORK_VERSION;
		fake->kind = fakes[index].kind;
		fake->ping = -1;
		fake->roster_count = (unsigned char)MIN(fakes[index].roster_count, P2P_LISTING_MAXIMUM_ROSTER);
		if (fake->roster_count)
			memcpy(fake->roster, fakes[index].roster, fake->roster_count * sizeof(fake->roster[0]));
		fake->roster_known = fake->roster_count > 0;
	}
	return index;
}

/* debug.browser_fake_big lists one extra marked game, so the join warning can be screenshot without a real host (set
HALO_NET_PLAYER_CAPACITY below 16 as well). A runtime switch: the game code is one guest build for every package, so it cannot be compiled out. */
static short lobby_browser_games_read(struct p2p_listing *games)
{
	short count;

	if (config_boolean("debug.browser_fake_games") && host_development_hooks())
		count = browser_fake_games(games);
	else
		count = lobby_browser_valid_games(games, (short)p2p_lobby_games(games, LOBBY_BROWSER_GAMES));
	if (config_boolean("debug.browser_fake_big") && count < LOBBY_BROWSER_GAMES)
	{
		/* (first, so it is on the first page of a long list) */
		struct p2p_listing *fake = &games[0];

		memmove(&games[1], &games[0], (size_t)count++ * sizeof(*games));
		memset(fake, 0, sizeof(*fake));
		memcpy(fake->identifier, "\xFA\x4B\x1D\x00\x00\x01", sizeof(fake->identifier));
		strcpy(fake->name, "BIG TEST GAME");
		strcpy(fake->map, "bloodgulch");
		strcpy(fake->gametype, "Slayer");
		fake->engine_type = 2;    /* (SLAYER, matching the gametype; 0 would read CO-OP) */
		fake->player_count = 12;
		fake->maximum_player_count = 16;
		fake->open = TRUE;
		fake->ping = 40;
	}
	return browser_filter_and_sort(games, count, &browser_list.hidden);
}

static short browser_games_reread(void)
{
	return lobby_browser_games_read(lobby_browser.games);
}

/* the game being joined, once its host is reached (the client's game from
it), else NULL */
static struct advertised_game *lobby_browser_joined_game(void)
{
	void *client = global_network_game_client_get();
	struct advertised_game *games = client ? network_game_client_get_available_games(client) : NULL;
	short index;

	for (index = 0; games && index < MAXIMUM_ADVERTISED_GAMES; index++)
	{
		if (network_game_client_advertised_game_is_valid(&games[index]) &&
			!memcmp(games[index].xnaddr + 2, lobby_browser.identifier, sizeof(lobby_browser.identifier)))
		{
			return &games[index];
		}
	}
	return NULL;
}

static void browser_name_set(struct widget_instance *cell, wchar_t *text)
{
	ui_widget_port_text_ellipsize(cell, text, ROW_TEXT_LENGTH);
	text_set(cell, text);
}

static void lobby_map_show(struct widget_instance *description, char const *map_name);

/* The frame rate the device's profile targets in a variable workload, which is what multiplayer and online
co-op run in, with the player's own display.frame_rate winning as it would in that game. "display" means one
frame for each refresh, so it is what the host says frames aim for at the display's refresh rate (halved in
Low Power Mode, host_frame_rate_display_target) and 60 where the host cannot tell; "unlimited" has no target, so it also reads as the display's rate. The hold of a large game to 30 fps
is the reason for the warning, not the target. */
#ifdef HALO_IOS
int host_sdl_display_target_fps(void);
#endif
static long browser_target_fps(void)
{
	char text[32], *end;
	long rate, refresh;

	if (!config_variable_string("display.frame_rate", text, sizeof(text)))
		return 60;
	rate = strtol(text, &end, 10);
	if (*text && !*end && rate >= 30 && rate <= 1000)
		return rate;
#ifdef HALO_IOS
	refresh = host_sdl_display_target_fps();
#else
	refresh = 0;
#endif
	return refresh >= 30 && refresh <= 1000 ? refresh : 60;
}

static void browser_detail_gametype_set(struct widget_instance *detail, short frame)
{
	struct widget_instance *picture = named(detail, "browser_detail_gametype", 0);

	if (picture)
		picture->animation.current_frame_index = frame;
}

/* a listing's second line, in its row and in its detail panel alike: its type, then its map */
static void browser_listing_subtitle(struct p2p_listing const *game, wchar_t *text, short size)
{
	wchar_t map[ROW_TEXT_LENGTH], type[P2P_LISTING_GAMETYPE_SIZE + 1];

	map_display_name(game->map, map);
	browser_listing_type_text(game, type, NUMBEROF(type));
	usnprintf(text, size - 1, L"%s%s%s", type, type[0] ? L" · " : L"", map);
}

static void browser_c_detail_update(struct widget_instance *list, wchar_t const *status)
{
	struct widget_instance *screen = screen_of(list);
	struct widget_instance *detail = panel_of(screen, HALO_MENU_PANEL_DETAIL), *child;
	struct p2p_listing const *game;
	wchar_t text[ROW_TEXT_LENGTH * 2], region[32];
	wchar_t const *host = L"";
	boolean present = browser_list.chosen >= 0 && browser_list.chosen < browser_list.count;

	if (!detail)
		return;
	/* This color-preserving wrapper is display-only, not a column-list pointer target. */
	child = named(detail, "browser_detail_content", 0);
	if (child)
		child->disabled = TRUE;
	for (child = detail->child; child; child = child->next)
		visible_set(child, present);
	/* With no game chosen the whole panel is hidden (no placeholder picture or empty labels); the reason
	   shows on the left, where the rows would be. */
	visible_set(detail, present);
	visible_set(named(screen, "browser_list_status", 0), !present);
	text_set(named(screen, "browser_list_status", 0), status);
	visible_set(named(screen, "browser_list_hint", 0), !present);
	/* (the connect line is the joining game's alone: another game chosen meanwhile shows its own details) */
	{
		boolean joining_chosen = present && lobby_browser.joining &&
			!memcmp(lobby_browser.games[browser_list.chosen].identifier, lobby_browser.identifier,
				sizeof(lobby_browser.identifier));
		wchar_t name[P2P_LISTING_NAME_SIZE + 1];

		visible_set(named(detail, "browser_connection_status", 0), joining_chosen);
		text_to_wide(lobby_browser.name, name, NUMBEROF(name));
		usnprintf(text, NUMBEROF(text) - 1, L"Connecting to %s...", name);
		browser_name_set(named(detail, "browser_connection_status", 0), text);
	}
	if (!present)
	{
		char const *const blank[] = { "browser_detail_name", "browser_detail_type", "browser_detail_rules",
			"browser_detail_host", "browser_detail_equipment", "browser_detail_big", "browser_join_reason",
			"browser_detail_net", "browser_detail_net_blocked" };
		char const *const hidden[] = { "browser_equipment_label", "browser_detail_big", "browser_join_reason",
			"browser_detail_net", "browser_detail_net_blocked", "browser_detail_password", "browser_detail_lock",
			"browser_detail_scrim" };
		short index;

		lobby_map_show(detail, "");
		browser_detail_gametype_set(detail, 6);
		for (index = 0; index < NUMBEROF(blank); index++)
			text_set(named(detail, blank[index], 0), L"");
		for (index = 0; index < NUMBEROF(hidden); index++)
			visible_set(named(detail, hidden[index], 0), FALSE);
		visible_set(named(detail, "browser_detail_equipment", 0), FALSE);
		visible_set(named(detail, "browser_host_label", 0), TRUE);
		visible_set(named(detail, "browser_detail_host", 0), TRUE);
		return;
	}
	game = &lobby_browser.games[browser_list.chosen];
	lobby_map_show(detail, game->map);
	/* (the name and the gametype line are drawn over the scrim along the picture's foot: it goes with them) */
	visible_set(named(detail, "browser_detail_scrim", 0), TRUE);
	/* The row icon's frames, drawn large; frame 6 is the "?" for no game. */
	browser_detail_gametype_set(detail, PIN(game->engine_type, 0, 5));
	text_to_wide(game->name, text, ROW_TEXT_LENGTH);
	browser_name_set(named(detail, "browser_detail_name", 0), text);
	browser_listing_subtitle(game, text, NUMBEROF(text));
	browser_name_set(named(detail, "browser_detail_type", 0), text);
	usnprintf(text, NUMBEROF(text) - 1, L"%s", browser_listing_cooperative(game) ? L"Co-op campaign" :
		game->has_teams ? L"Teams" : L"Free for all");
	browser_name_set(named(detail, "browser_detail_rules", 0), text);
	/* Listings do not advertise loadouts, tracker settings, score limits, or time limits. */
	visible_set(named(detail, "browser_detail_equipment", 0), FALSE);
	visible_set(named(detail, "browser_equipment_label", 0), FALSE);
	switch (p2p_listing_server_kind(game))
	{
	case P2P_SERVER_DEDICATED: host = L"Dedicated"; break;
	case P2P_SERVER_PLAYER: host = L"Player-hosted"; break;
	case P2P_SERVER_DELTA: host = L"Delta"; break;
	case P2P_SERVER_LAN: host = L"LAN"; break;
	default: break;
	}
	text_to_wide(game->region, region, NUMBEROF(region));
	usnprintf(text, NUMBEROF(text) - 1, L"%s%s%s", host,
		host[0] && game->from_master && region[0] ? L" · " : L"", game->from_master ? region : L"");
	browser_name_set(named(detail, "browser_detail_host", 0), text);
	visible_set(named(detail, "browser_host_label", 0), text[0] != 0);
	visible_set(named(detail, "browser_detail_host", 0), text[0] != 0);
	usnprintf(text, NUMBEROF(text) - 1, L"BIG GAME · MAY NOT HOLD %ld FPS", browser_target_fps());
	browser_name_set(named(detail, "browser_detail_big", 0), text);
	/* (a game that cannot be joined shows why in the line below, in this notice's place) */
	visible_set(named(detail, "browser_detail_big", 0),
		player_capacity_marked(game->player_count, game->maximum_player_count) &&
		browser_join_block(game) == _browser_join_ok);
	/* The info pills (one style, in states: normal, blue; blocked by the network version or the kind of game, gray as
	the disabled rows are, never red; a password's carries a lock). Every pill is set on every update, shown or not,
	so none depends on what an earlier game or screen left (the panel's blanking above hides them all). */
	{
		struct widget_instance *net = named(detail, "browser_detail_net", 0);
		short join_block = browser_join_block(game);
		boolean blocked = join_block == _browser_join_kind || join_block == _browser_join_version;

		usnprintf(text, NUMBEROF(text) - 1, L"NET v%d", game->network_version);
		/* (the pill widget carries the frame and the normal text; a blocked pill's text is the gray overlay's) */
		text_set(net, blocked ? L"" : text);
		text_set(named(detail, "browser_detail_net_blocked", 0), text);
		if (net)
			net->animation.current_frame_index = blocked ? 1 : 0;
		visible_set(net, TRUE);
		visible_set(named(detail, "browser_detail_net_blocked", 0), blocked);
		visible_set(named(detail, "browser_detail_password", 0), game->locked);
		visible_set(named(detail, "browser_detail_lock", 0), game->locked);
	}
	{
		short block = browser_join_block(game);
		boolean usable = block == _browser_join_ok && !browser_join_under_way();

		/* (why JOIN GAME is unusable shows in the detail box: browser_bar_update dims it, and A on a row says why) */
		browser_join_block_text(game, block, text, NUMBEROF(text));
		visible_set(named(detail, "browser_join_reason", 0), !usable && text[0] != 0);
		browser_name_set(named(detail, "browser_join_reason", 0), text);
	}
}

/* JOIN GAME is the screen's bar action on A. It always reads JOIN GAME (CONNECTING while joining), and is dimmed while
the chosen game cannot be joined, or no game is chosen. */
static void browser_bar_update(struct widget_instance *list)
{
	struct widget_instance *screen = screen_of(list);
	boolean present = browser_list.chosen >= 0 && browser_list.chosen < browser_list.count;

	ui_widget_port_bar_dim(screen, _gamepad_analog_button_a, !present ||
		browser_join_block(&lobby_browser.games[browser_list.chosen]) != _browser_join_ok || browser_join_under_way());
}


/* A posted join completion must reach a row even if the player moved to chips or the legend meanwhile. */
static void browser_ready_post(struct widget_instance *list)
{
	list_detail_ready_focus(&browser_kind, list);
	join_press_post(list->focused_child, lobby_browser.controller);
}


static void browser_filters_update(struct widget_instance *widget)
{
	wchar_t text[ROW_TEXT_LENGTH];

	settings_each(screen_of(widget), setting_changed_save);
	browser_list.count = lobby_browser_games_read(lobby_browser.games);
	usnprintf(text, NUMBEROF(text) - 1, L"SHOWING %d OF %d", browser_list.count, browser_list.count + browser_list.hidden);
	text_set(named(screen_of(widget), "browser_filter_status", 0), text);
}

/* The chips' FILTER toggle: opens the filters screen, and keeps the browsing session while it is open (the list is
not cleared when the browser's screen is replaced: lobby_browser_end), then the focus returns to the chips. */
static boolean browser_filters_open(struct widget_instance *widget, boolean *widget_deleted)
{
	browser_filters_returning = TRUE;
	if (ui_widget_port_open(widget, FILTERS_NAME, widget_deleted))
		return TRUE;
	browser_filters_returning = FALSE;
	return campaign_fail();
}

static boolean browser_filters_reset(struct widget_instance *widget)
{
	settings_each(screen_of(widget), setting_default_show);
	settings_each(screen_of(widget), setting_changed_save);
	return TRUE;
}

/* a game's row: its name, its type and map (or that it is being joined), its type's icon, and its players */
static void browser_row_fill(struct widget_instance *row, short index)
{
	struct p2p_listing const *game = &lobby_browser.games[index];
	struct widget_instance *icon = named(row, "server_item_type", 0);
	struct widget_instance *gauge = named(row, "server_item_gauge", 0);
	wchar_t text[ROW_TEXT_LENGTH * 2];

	text_to_wide(game->name, text, ROW_TEXT_LENGTH);
	browser_name_set(named(row, "server_item_server_name", 0), text);
	browser_listing_subtitle(game, text, NUMBEROF(text));
	/* (the game being joined says so on its own row) */
	if (lobby_browser.joining && !memcmp(game->identifier, lobby_browser.identifier, sizeof(game->identifier)))
		usnprintf(text, NUMBEROF(text) - 1, L"Connecting...");
	browser_name_set(named(row, "server_item_map", 0), text);
	if (icon)
		icon->animation.current_frame_index = (short)PIN(game->engine_type, 0, 5);
	gauge->animation.current_frame_index = game->maximum_player_count ?
		(short)PIN((game->player_count * 32 + game->maximum_player_count / 2) / game->maximum_player_count, 0, 32) : 0;
	usnprintf(text, ROW_TEXT_LENGTH - 1, L"%d", game->player_count);
	text_set(named(row, "server_item_players", 0), text);
}

/* The server browser's own work each frame (list_detail_update): a game being joined, reached or given up. */
static void lobby_browser_tick(struct widget_instance *list)
{
	unsigned long now = system_milliseconds();
	short rows = list_detail_rows(&browser_kind, list);

	/* joining: once the host is reached, its game joined (by an A press, on
	its row); given up after a while */
	if (lobby_browser.ready && now - lobby_browser.ready_time > 3000 &&
		now - lobby_browser.join_time <= LOBBY_BROWSER_JOIN_TIMEOUT)
	{
		lobby_browser.ready_time = now;
		browser_ready_post(list);
	}
	if (lobby_browser.joining)
	{
		if (lobby_browser.ready)
		{
			/* (its press posted: waiting for it, or for the timeout) */
			if (now - lobby_browser.join_time > LOBBY_BROWSER_JOIN_TIMEOUT)
				lobby_browser.joining = lobby_browser.ready = FALSE;
		}
		else if (lobby_browser_joined_game())
		{
			short index;

			lobby_browser.ready = TRUE;
			for (index = 0; index < browser_list.count; index++)
			{
				if (!memcmp(lobby_browser.games[index].identifier, lobby_browser.identifier, 6) &&
					index >= browser_list.first && index < browser_list.first + rows)
				{
					list_detail_focus_row(&browser_kind, list, (short)(index - browser_list.first));
				}
			}
			lobby_browser.ready_time = now;
			browser_ready_post(list);
		}
		else if (now - lobby_browser.join_time > LOBBY_BROWSER_JOIN_TIMEOUT && !browser_client_join_under_way())
		{
			if (!lobby_browser.from_delta)
				p2p_lobby_mark_failed(lobby_browser.identifier);
			csmemcpy(lobby_browser.failed_name, lobby_browser.name, sizeof(lobby_browser.failed_name));
			lobby_browser.failed_nat_strict = p2p_nat_strict();
			lobby_browser.joining = FALSE;
			platform_log("menus: could not reach the server browser's game " HOST_LOG_PRIVATE, lobby_browser.name);
			/* (a failed join says so and why, in a dialog, not a line that a moved selection hides) */
			{
				wchar_t message[ROW_TEXT_LENGTH * 3], failed[P2P_LISTING_NAME_SIZE + 1];

				text_to_wide(lobby_browser.failed_name, failed, NUMBEROF(failed));
				usnprintf(message, NUMBEROF(message) - 1, lobby_browser.failed_nat_strict ?
					L"Couldn't reach %s. Your network may be blocking it. Try turning on UPnP Port Forwarding in Network Settings." :
					L"Couldn't reach %s.", failed);
				display_error_text_deferred(message, NONE);
			}
		}
	}
}

/* The server browser's line below the rows: shown in the list's place only while no game is chosen (a chosen game's reason
is the detail panel's). */
static void lobby_browser_status(wchar_t *text, short size)
{
	unsigned long now = system_milliseconds();

	if (!config_boolean("network.public_lobby"))
		usnprintf(text, size - 1, L"The public game list is turned off.");
	else if (!browser_list.count && browser_list.hidden)
	{
		usnprintf(text, size - 1, L"No games match your filters. %d are hidden.",
			browser_list.hidden);
	}
	else if (!browser_list.count)
	{
		int newer, older;

		p2p_lobby_other_versions(&newer, &older);
		switch (halo_internet_browser_empty(p2p_servers_status(),
			now - lobby_browser.begin_time < LOBBY_BROWSER_LOOK_TIME, newer, older))
		{
		case HALO_INTERNET_BROWSER_LOOKING:
			usnprintf(text, size - 1, L"Looking for public games...");
			break;
		case HALO_INTERNET_BROWSER_NO_SERVERS:
			usnprintf(text, size - 1, L"Couldn't reach the matchmaking servers. Check your internet connection.");
			break;
		/* (the list shows only this build's network version) */
		case HALO_INTERNET_BROWSER_NEWER_ONLY:
			usnprintf(text, size - 1, L"No games on version %d. %d are on a newer version, so update the game to join them.",
				HALO_PORT_NETWORK_VERSION, newer);
			break;
		case HALO_INTERNET_BROWSER_OLDER_ONLY:
			usnprintf(text, size - 1, L"No games on version %d. %d are on an older version.",
				HALO_PORT_NETWORK_VERSION, older);
			break;
		default:
			usnprintf(text, size - 1, L"No public games right now.");
			break;
		}
	}
	else
		text[0] = 0;
}

/* the game's host reached by its invite (joined, once it is reached:
lobby_browser_tick) */
static boolean lobby_browser_join(struct p2p_listing const *game, short controller)
{
	if (!p2p_join_invite(game->invite))
		return FALSE;
	csmemcpy(lobby_browser.identifier, game->identifier, sizeof(lobby_browser.identifier));
	csmemcpy(lobby_browser.name, game->name, sizeof(lobby_browser.name));
	lobby_browser.from_delta = game->from_delta != 0;
	lobby_browser.roster_count = game->roster_known ? (short)PIN(game->roster_count, 0, P2P_LISTING_MAXIMUM_ROSTER) : 0;
	csmemcpy(lobby_browser.roster, game->roster, sizeof(lobby_browser.roster));
	lobby_browser.joining = TRUE;
	lobby_browser.ready = FALSE;
	lobby_browser.join_time = system_milliseconds();
	lobby_browser.controller = controller;
	ui_play_audio_feedback_sound(SOUND_FORWARD);
	return TRUE;
}

/* a game reached, joined: one under way whose players are known (roster_count of roster) shows its pre-join lobby
first (PREVIEW_NAME), its players there with this machine's joining them; any other is joined at once, for a lobby
with no one to show tells nothing the browser's row did not */
static boolean lobby_join_reset(void);
static boolean prejoin_open_or_join(struct widget_instance *widget, short controller, struct advertised_game *game,
	struct p2p_roster_player const *roster, short roster_count, boolean *widget_deleted)
{
	/* (a real game ends a fake's pre-join lobby: prejoin_fake_open) */
	if (!prejoin_fake_game(game))
		prejoin_fake.active = FALSE;
	if (advertised_in_progress(game) && roster && roster_count > 0)
	{
		/* (player 1 joining it: others join them there) */
		if (!multiplayer_player(controller))
			return FALSE;
		csmemcpy(multiplayer.preview_key_id, game->key_id, sizeof(multiplayer.preview_key_id));
		csmemcpy(multiplayer.preview_xnaddr, game->xnaddr, sizeof(multiplayer.preview_xnaddr));
		multiplayer.preview_roster_count = (short)PIN(roster_count, 0, P2P_LISTING_MAXIMUM_ROSTER);
		csmemcpy(multiplayer.preview_roster, roster,
			sizeof(multiplayer.preview_roster[0]) * multiplayer.preview_roster_count);
		/* (its roster panels start at their top, as the lobby's do) */
		lobby_join_reset();
		return ui_widget_port_open(widget, PREVIEW_NAME, widget_deleted);
	}
	if (!game->open)
		return campaign_fail();
	if (!multiplayer_player(controller))
		return FALSE;
	return ui_widget_port_join(widget, game, LOBBY_NAME, widget_deleted);
}

/* a fake listing's pre-join lobby (lobby_browser_select, debug.browser_fake_games): its advertisement made up from the
listing, with no host behind it (prejoin_fake) */
static boolean prejoin_fake_open(struct widget_instance *widget, short controller, struct p2p_listing const *game,
	boolean *widget_deleted)
{
	struct advertised_game *fake = &prejoin_fake.game;
	short index;

	memset(fake, 0, sizeof(*fake));
	csmemcpy(fake->key_id, game->identifier, MIN(sizeof(fake->key_id), sizeof(game->identifier)));
	csmemcpy(fake->xnaddr + 2, game->identifier, MIN(sizeof(fake->xnaddr) - 2, sizeof(game->identifier)));
	for (index = 0; index < (short)NUMBEROF(fake->game_name) - 1 && game->name[index]; index++)
		fake->game_name[index] = (unsigned char)game->name[index];
	snprintf(fake->map_name, sizeof(fake->map_name), "%s", game->map);
	fake->engine_type = game->engine_type;
	fake->player_count = (word)game->player_count;
	fake->machine_count = (word)game->player_count;
	fake->maximum_player_count = game->maximum_player_count;
	fake->open = TRUE;
	fake->valid = TRUE;
	for (index = 0; index < game->roster_count && index < P2P_LISTING_MAXIMUM_ROSTER; index++)
	{
		if (game->roster[index].team >= 0)
			fake->has_teams = TRUE;
	}
	prejoin_fake.active = TRUE;
	return prejoin_open_or_join(widget, controller, fake, game->roster, game->roster_count, widget_deleted);
}

/* the server browser's rows: a row (or the confirm of the big-game dialog) joins its game's invite, a game with a password once its
screen has it; the A press posted once its host is reached joins its game
(or shows its lobby, if under way) */
static boolean lobby_browser_select(struct widget_instance *widget, short controller, short row,
	boolean *widget_deleted, boolean confirmed)
{
	struct p2p_listing const *game;
	short index;

	/* (the press posted: whatever has the focus) */
	if (lobby_browser.ready)
	{
		struct advertised_game *found = lobby_browser_joined_game();

		lobby_browser.joining = lobby_browser.ready = FALSE;
		if (!found || !network_game_client_advertised_game_compatible(global_network_game_client_get(), found, TRUE))
			return campaign_fail();
		/* (a join under way, or a client that is not idle: the request is ignored, the join goes on) */
		if (!network_game_client_can_initiate_join(global_network_game_client_get(), found))
			return TRUE;
		return prejoin_open_or_join(widget, controller, found, lobby_browser.roster, lobby_browser.roster_count,
			widget_deleted);
	}
	/* (what is left is a row's A or Start, or the big-game dialog's confirm: the browser's buttons have their own
	events, "port browser filters open", "port browser ip open" and "port browser create", and its lists refresh
	themselves, so no widget name is matched here) */
	if (row == NONE && !confirmed)
		return TRUE;
	if (browser_join_under_way())
		return TRUE;
	index = row != NONE ? (short)(browser_list.first + row) : browser_list.chosen;
	if (index < 0 || index >= browser_list.count)
		return campaign_fail();
	game = confirmed ? &browser_join_big.game : &lobby_browser.games[index];
	if (browser_join_block(game) != _browser_join_ok)
	{
		/* (a join that cannot start says why, in a dialog: the error sound alone does not) */
		wchar_t reason[ROW_TEXT_LENGTH * 2];

		browser_join_block_text(game, browser_join_block(game), reason, NUMBEROF(reason));
		display_error_text_deferred(reason, NONE);
		return campaign_fail();
	}
	if (!confirmed && player_capacity_marked(game->player_count, game->maximum_player_count))
		return browser_join_big_ask(widget, controller, game, NULL, widget_deleted);
	/* (a game with a password: its screen asks for it, then joins) */
	if (game->locked)
	{
		lobby_browser.password_game = *game;
		lobby_browser.controller = controller;
		return ui_widget_port_open(widget, PASSWORD_NAME, widget_deleted);
	}
	/* (a fake game with a roster, development builds only: its pre-join lobby, as a Delta game's would show) */
	if (game->identifier[0] == 0xFA && game->roster_known && config_boolean("debug.browser_fake_games") &&
		host_development_hooks())
		return prejoin_fake_open(widget, controller, game, widget_deleted);
	return lobby_browser_join(game, controller) || campaign_fail();
}

/* ---- the server browser's password screen (a game with a password
chosen: lobby_browser_select, tools/port_settings.py): its password typed at
once, shown as stars; JOIN GAME, or Enter, joins the game with it if it is
the game's (the browser, back again, goes on with the join), else its help
says it is not and the typing begins again */

/* its help's lines (tools/port_settings.py's) */
enum
{
	_password_help_ask = 1,
	_password_help_wrong,
	_password_help_failed,
};

static struct
{
	char text[PASSWORD_LENGTH + 1];
	short help;
	/* shown as stars (X, the legend's HIDE/SHOW); plain text by default */
	boolean hidden;
} password_screen;

static void password_screen_done(char const *text)
{
	snprintf(password_screen.text, sizeof(password_screen.text), "%s", text);
}

/* The bar's A caption on the password and code screens follows the selected
row, like SERVER SETUP's: EDIT on the field (A opens or closes the keyboard),
JOIN GAME on the JOIN GAME row. The password screen's X: HIDE while the text
shows, SHOW while stars. (A screen without that action is left alone.) */
static void legend_accept_caption(struct widget_instance *list, boolean join)
{
	struct widget_instance *screen = screen_of(list);

	ui_widget_port_bar_caption(screen, _gamepad_analog_button_a, (short)(join ? 1 : 0));
	ui_widget_port_bar_caption(screen, _gamepad_analog_button_x, (short)(password_screen.hidden ? 1 : 0));
}

/* the JOIN GAME row has the focus (the screen's list) */
static boolean join_row_focused(struct widget_instance *list)
{
	struct widget_instance *join = named(list, "button_ok", 0);

	while (list && list != join && list->focused_child)
		list = list->focused_child;
	return join && list == join;
}

/* "port password init" */
static boolean password_screen_initialize(struct widget_instance *list)
{
	struct widget_instance *row = named(list, "op_password", 0);

	password_screen.text[0] = 0;
	password_screen.help = _password_help_ask;
	password_screen.hidden = FALSE;
	if (row)
	{
		text_field_start(row, "", PASSWORD_LENGTH,
			password_screen_done, password_screen.hidden ? HALO_TEXT_FIELD_PASSWORD : HALO_TEXT_FIELD_PLAIN);
		/* (debug.menu_text_seed: text already held, the keyboard closed; a leading '*' starts it hidden) */
		const char *seed = config_string("debug.menu_text_seed");
		if (seed[0])
		{
			if (seed[0] == '*')
			{
				password_screen.hidden = TRUE;
				text_field.masked = TRUE;
				seed++;
			}
			if (seed[0])
				text_field_insert(seed);
			text_field_end(TRUE);
		}
	}
	return TRUE;
}

/* "port password update" */
static void password_screen_update(struct widget_instance *list)
{
	struct widget_instance *help = list->parameters.list.extended_description;
	char stars[PASSWORD_LENGTH + 1];
	short index;

	for (index = 0; password_screen.text[index] && index < PASSWORD_LENGTH; index++)
		stars[index] = password_screen.hidden ? '*' : password_screen.text[index];
	stars[index] = 0;
	text_field_show(named(list, "password_value", 0), stars, text_field_editing(named(list, "op_password", 0)));
	if (help)
		help->parameters.text_box.string_list_index = password_screen.help;
	legend_accept_caption(list, join_row_focused(list));
}

/* "port password join" (JOIN GAME, and Enter: password_screen_edit) */
static boolean password_screen_join(struct widget_instance *widget, boolean *widget_deleted)
{
	struct p2p_listing game = lobby_browser.password_game;
	struct widget_instance *row = named(screen_of(widget), "op_password", 0);

	if (text_field_editing(NULL))
		text_field_end(TRUE);
	if (!p2p_listing_unlock(&game, password_screen.text))
	{
		password_screen.help = _password_help_wrong;
		password_screen.text[0] = 0;
		if (row)
			text_field_start(row, "", PASSWORD_LENGTH,
			password_screen_done, password_screen.hidden ? HALO_TEXT_FIELD_PASSWORD : HALO_TEXT_FIELD_PLAIN);
		return campaign_fail();
	}
	if (!lobby_browser_join(&game, lobby_browser.controller))
	{
		password_screen.help = _password_help_failed;
		return campaign_fail();
	}
	password_screen.text[0] = 0;
	lobby_browser.password_joined = TRUE;
	ui_widget_port_go_back(widget);
	*widget_deleted = TRUE;
	return TRUE;
}

/* "port password back" (B, Escape): back to the browser at once, though the
password is being typed */
static boolean password_screen_back(struct widget_instance *widget, boolean *widget_deleted)
{
	if (text_field_editing(NULL))
		text_field_end(FALSE);
	password_screen.text[0] = 0;
	ui_widget_port_go_back(widget);
	*widget_deleted = TRUE;
	return TRUE;
}

/* "port password edit" (the field's row's A: the typing begins, or ends with
the text kept; it never joins, JOIN GAME does) */
static boolean password_screen_edit(struct widget_instance *row, boolean *widget_deleted)
{
	(void)widget_deleted;
	if (text_field_editing(row))
		text_field_finish(FALSE);
	else
		text_field_start(row, password_screen.text, PASSWORD_LENGTH,
			password_screen_done, password_screen.hidden ? HALO_TEXT_FIELD_PASSWORD : HALO_TEXT_FIELD_PLAIN);
	return TRUE;
}

/* "port password togglehide" (X, the bar's HIDE / SHOW): the text as stars
or plain. While typing, X's key is a letter (a keyboard's E), so the bar's
action is declared while_typing="pointer" and only a tap or a click arrives
here then (ui_widget.c). */
static boolean password_screen_togglehide(void)
{
	password_screen.hidden = !password_screen.hidden;
	if (text_field_editing(NULL))
		text_field.masked = password_screen.hidden;
	return TRUE;
}

/* "gamespy screen update": the internet games' rows, the one chosen's panel and the chips' counts */
static void browser_update(struct widget_instance *list)
{
	/* (back on the list of games: a host that left the profile picker without a profile is not waiting any more) */
	host_profile.controller = NONE;
	list_detail_update(&browser_kind, list);
}

/* Direct Link: a friend's join code (p2p_code.h) or an invite link typed or pasted, then JOIN GAME. The screen then
says how connecting goes and joins the host's game by itself when it comes (halo_direct_link.h decides the step), so
there is no list of games to pick from: Direct Link has no host to choose. An invite taken from a link opens the same
screen already connecting. */
enum
{
	_code_help_ask = 1,
	_code_help_not_one,
};

static struct
{
	char text[TEXT_FIELD_LENGTH];
	short help;
	/* a code or link was accepted here (or an invite was taken): the status line replaces the help */
	boolean sent;
	short controller;
	boolean ready;
	unsigned long posted_time;
} code_screen;

unsigned long platform_real_milliseconds(void);

static void code_screen_done(char const *text)
{
	snprintf(code_screen.text, sizeof(code_screen.text), "%s", text);
}

/* the host's game among the client's: the one a peer's (a code's or an invite's) answers advertise */
static struct advertised_game *direct_link_game(void)
{
	void *client = global_network_game_client_get();
	struct advertised_game *games = client ? network_game_client_get_available_games(client) : NULL;
	short index;

	for (index = 0; games && index < MAXIMUM_ADVERTISED_GAMES; index++)
	{
		if (network_game_client_advertised_game_is_valid(&games[index]) && game_from_peer(&games[index]))
			return &games[index];
	}
	return NULL;
}

/* the step and the line that says it (the line is empty before a code is sent) */
static enum halo_direct_link_step direct_link_step(wchar_t *text, short size, struct advertised_game **game_out)
{
	int seconds = 0, over = 0, version = 0;
	int stage = p2p_join_status(&seconds, &over, &version);
	struct advertised_game *game = direct_link_game();
	boolean compatible = !game || network_game_client_advertised_game_compatible(global_network_game_client_get(), game, FALSE);
	enum halo_direct_link_step step;

	if (multiplayer.invite_pending)
		code_screen.sent = TRUE;
	/* (an earlier join's stage is nothing until this screen sent one) */
	step = halo_direct_link_step(code_screen.sent, code_screen.sent ? stage : P2P_JOIN_NONE, code_screen.sent && over,
		game != NULL, compatible, game && advertised_in_progress(game));
	if (game_out)
		*game_out = game;
	text[0] = 0;
	/* (screenshots: a state shown without a host, in development builds only) */
	if (host_development_hooks() && config_integer("debug.direct_link_state") >= 1)
	{
		long forced = config_integer("debug.direct_link_state");

		if (forced == 1)
			direct_link_status(text, size, P2P_JOIN_ASKING, 7, 0);
		else if (forced == 2)
			direct_link_status(text, size, P2P_JOIN_NOT_FOUND, 0, 0);
		else
			usnprintf(text, size - 1, NETWORK_VERSION_INCOMPATIBLE_FORMAT, DIRECT_LINK_STATE_PREVIEW_VERSION);
		text[size - 1] = 0;
		return forced == 1 ? HALO_DIRECT_LINK_WAIT : forced == 2 ? HALO_DIRECT_LINK_FAILED : HALO_DIRECT_LINK_BLOCKED;
	}
	switch (step)
	{
	case HALO_DIRECT_LINK_ASK:
		break;
	case HALO_DIRECT_LINK_WAIT:
	case HALO_DIRECT_LINK_FAILED:
		if (stage != P2P_JOIN_NONE)
			direct_link_status(text, size, stage, seconds, version);
		else
		{
			int code_status = p2p_join_code_status();

			usnprintf(text, size - 1, L"%s",
				multiplayer.invite_pending ? L"Connecting to the host..." :
				code_status == P2P_CODE_LOOKING ? L"Looking up the join code..." :
				code_status == P2P_CODE_FOUND ? L"Found the game: connecting to its host..." :
				code_status == P2P_CODE_REACHED ? L"Reached the host: waiting for its game..." :
				code_status == P2P_CODE_NOT_FOUND ? L"No game has that join code. Check it and try again." :
				L"Connecting to the host...");
		}
		break;
	case HALO_DIRECT_LINK_BLOCKED:
		{
			char const *reason = halo_network_kind_reason(advertised_kind(game));

			if (network_game_client_advertised_game_needs_enemy_vehicle_entry(global_network_game_client_get(), game))
				code_text_show(HALO_NETWORK_ENEMY_VEHICLE_ENTRY_LABEL, text, size);
			else if (reason)
				code_text_show(reason, text, size);
			else
				usnprintf(text, size - 1, NETWORK_VERSION_INCOMPATIBLE_FORMAT,
					network_game_client_advertised_game_version(global_network_game_client_get(), game));
		}
		break;
	case HALO_DIRECT_LINK_JOIN:
	case HALO_DIRECT_LINK_UNDER_WAY:
		usnprintf(text, size - 1, L"Joining %s...", game->game_name);
		break;
	}
	text[size - 1] = 0;
	return step;
}

/* "port code init": the games' client begins searching, and typing begins at once, with an invite link already on
the clipboard (where there is one) in the field */
static boolean code_screen_initialize(struct widget_instance *list, struct event_record *event, boolean *widget_deleted)
{
	struct widget_instance *row = named(list, "op_code", 0);
	char clipboard[TEXT_FIELD_LENGTH];

	code_screen.text[0] = 0;
	if (platform_clipboard_get(clipboard, sizeof(clipboard)) && strstr(clipboard, "halo://join/"))
		snprintf(code_screen.text, sizeof(code_screen.text), "%s", clipboard);
	code_screen.help = _code_help_ask;
	/* (an invite taken before this screen opened: already connecting, and the game it joins is pressed for the
	screen's player; JOIN GAME pressed later names its own controller) */
	code_screen.sent = multiplayer.invite_pending;
	code_screen.controller = event_controller(list, event);
	code_screen.ready = FALSE;
	ui_widget_port_browse(list, event, widget_deleted);
	if (row && !code_screen.sent)
	{
		text_field_begin(row, code_screen.text, TEXT_FIELD_LENGTH - 1, code_screen_done);
		if (config_string("debug.menu_text_seed")[0])
		{
			text_field_insert(config_string("debug.menu_text_seed"));
			text_field_end(TRUE);
		}
	}
	return TRUE;
}

/* "port code update": the help before a code is sent, the status line after; and once the host's game is here, A is
posted to the JOIN GAME row (joining replaces widgets only in event dispatch) */
static void code_screen_update(struct widget_instance *list)
{
	struct widget_instance *help = list->parameters.list.extended_description;
	struct widget_instance *status = named(screen_of(list), "code_status", 0);
	struct widget_instance *join = named(list, "button_ok", 0);
	wchar_t text[ROW_TEXT_LENGTH * 2];
	enum halo_direct_link_step step = direct_link_step(text, NUMBEROF(text), NULL);
	unsigned long now = platform_real_milliseconds();

	text_field_show(named(list, "code_value", 0), code_screen.text, text_field_editing(named(list, "op_code", 0)));
	if (help)
		help->parameters.text_box.string_list_index = code_screen.help;
	visible_set(help, step == HALO_DIRECT_LINK_ASK);
	visible_set(status, step != HALO_DIRECT_LINK_ASK);
	text_set_length(status, text, NUMBEROF(text));
	legend_accept_caption(list, join_row_focused(list));
	if ((step == HALO_DIRECT_LINK_JOIN || step == HALO_DIRECT_LINK_UNDER_WAY) && join &&
		(!code_screen.ready || now - code_screen.posted_time > 1000))
	{
		code_screen.ready = TRUE;
		code_screen.posted_time = now;
		join_press_post(join, code_screen.controller);
	}
}

/* "port code join" (JOIN GAME, and Enter: code_screen_edit): the game once it is here, else the code or link typed */
static boolean code_screen_join(struct widget_instance *widget, short controller, boolean *widget_deleted)
{
	struct widget_instance *row = named(screen_of(widget), "op_code", 0);
	struct advertised_game *game = NULL;
	wchar_t text[ROW_TEXT_LENGTH * 2];
	enum halo_direct_link_step step = direct_link_step(text, NUMBEROF(text), &game);

	code_screen.controller = controller;
	if (text_field_editing(NULL))
		text_field_end(TRUE);
	if (step == HALO_DIRECT_LINK_BLOCKED)
		return campaign_fail();
	if (step == HALO_DIRECT_LINK_JOIN || step == HALO_DIRECT_LINK_UNDER_WAY)
	{
		code_screen.sent = code_screen.ready = FALSE;
		if (!multiplayer_player(controller))
			return FALSE;
		/* (Direct Link names no players: a game under way is joined at once) */
		if (step == HALO_DIRECT_LINK_UNDER_WAY)
			return prejoin_open_or_join(widget, controller, game, NULL, 0, widget_deleted);
		return ui_widget_port_join(widget, game, LOBBY_NAME, widget_deleted);
	}
	/* (connecting with nothing new typed: nothing to do but wait) */
	if (step == HALO_DIRECT_LINK_WAIT && !code_screen.text[0])
		return TRUE;
	if (!p2p_join_code(code_screen.text))
	{
		platform_log("menus: that is neither a join code nor an invite link (%d characters)",
			(int)strlen(code_screen.text));
		code_screen.help = _code_help_not_one;
		code_screen.sent = FALSE;
		if (row)
			text_field_begin(row, code_screen.text, TEXT_FIELD_LENGTH - 1, code_screen_done);
		return campaign_fail();
	}
	/* (the code stays in the field: JOIN GAME again sends it again) */
	code_screen.sent = TRUE;
	code_screen.ready = FALSE;
	return TRUE;
}

/* "port code back" (B, Escape): back at once */
static boolean code_screen_back(struct widget_instance *widget, boolean *widget_deleted)
{
	if (text_field_editing(NULL))
		text_field_end(FALSE);
	code_screen.text[0] = 0;
	code_screen.sent = FALSE;
	invite_return_restore();
	ui_widget_port_go_back(widget);
	*widget_deleted = TRUE;
	return TRUE;
}

/* "port code edit" (the field's row's A: the typing begins, or ends with the
text kept; it never joins, JOIN GAME does) */
static boolean code_screen_edit(struct widget_instance *row, boolean *widget_deleted)
{
	(void)widget_deleted;
	if (text_field_editing(row))
		text_field_finish(FALSE);
	else
		text_field_begin(row, code_screen.text, TEXT_FIELD_LENGTH - 1, code_screen_done);
	return TRUE;
}

/* Direct IP's fields share the same input and completion rules as the other forms. */
static char direct_address[TEXT_FIELD_LENGTH], direct_port[6] = "5150";
static struct
{
	struct halo_direct_target target;
	boolean pending, ready;
	short controller;
	uint32_t start_time, posted_time;
} direct_join;

unsigned long platform_real_milliseconds(void);
void dispose_global_network_game_client(void);
void dispose_global_network_game_server(void);
boolean ui_widget_port_join_direct(struct widget_instance *widget, void *game, char const *lobby_name,
	boolean *widget_deleted, word port);

static void direct_ip_cancel(void)
{
	direct_join.pending = direct_join.ready = FALSE;
	halo_direct_ip_probe_set(NULL);
}

static boolean direct_ip_fail(wchar_t const *message)
{
	direct_ip_cancel();
	display_error_text_deferred(message, NONE);
	return campaign_fail();
}

/* A fresh browse has no stale advertisements. Match XNADDR's IPv4 bytes,
not a browser row, whose identity can change while discovery runs. */
static struct advertised_game *direct_ip_game(void)
{
	void *client = global_network_game_client_get();
	struct advertised_game *games = client ? network_game_client_get_available_games(client) : NULL;
	short index;
	for (index = 0; games && index < MAXIMUM_ADVERTISED_GAMES; index++)
		if (network_game_client_advertised_game_is_valid(&games[index]) &&
			!memcmp(games[index].xnaddr + 8, &direct_join.target.address, 4))
			return &games[index];
	return NULL;
}

static void direct_address_done(char const *text) { snprintf(direct_address, sizeof(direct_address), "%s", text); }
static void direct_port_done(char const *text) { snprintf(direct_port, sizeof(direct_port), "%s", text); }

static boolean direct_ip_edit(struct widget_instance *widget)
{
	struct widget_instance *row = widget;
	boolean address = strstr(widget->name, "address") != NULL;
	if (strncmp(row->name, "op_", 3)) row = row->parent;
	if (!row) return FALSE;
	direct_ip_cancel();
	if (text_field_editing(row)) text_field_end(TRUE);
	else if (address) text_field_begin(row, direct_address, sizeof(direct_address) - 1, direct_address_done);
	else text_field_begin_number(row, direct_port, sizeof(direct_port) - 1, direct_port_done);
	return TRUE;
}

static boolean direct_ip_initialize(struct widget_instance *list)
{
	struct widget_instance *row = named(list, "op_server_address", 0);

	direct_ip_cancel();
	direct_address[0] = 0;
	snprintf(direct_port, sizeof(direct_port), "5150");
	if (row) direct_ip_edit(row);
	return TRUE;
}

static void direct_ip_update(struct widget_instance *list)
{
	struct widget_instance *address = named(list, "op_server_address", 0);
	struct widget_instance *port = named(list, "op_server_port", 0);
	text_field_show(named(list, "server_address_value_label", 0), direct_address,
		address && text_field_editing(address));
	text_field_show(named(list, "server_port_value_label", 0), direct_port,
		port && text_field_editing(port));
	if (direct_join.pending)
	{
		uint32_t now = (uint32_t)platform_real_milliseconds();
		if ((uint32_t)(now - direct_join.start_time) >= HALO_DIRECT_IP_TIMEOUT)
			direct_ip_fail(L"Unable to join the game.\r\nThe host did not answer.");
		else if (direct_ip_game() && (!direct_join.ready || (uint32_t)(now - direct_join.posted_time) > 1000))
		{
			struct widget_instance *row;
			/* Joining replaces widgets only in event dispatch, as the server
			browser does. Its posted A must select JOIN GAME, not a field. */
			for (row = list->child; row; row = row->next)
				if (!strcmp(row->name, "direct_ip_button_join"))
				{
					direct_join.ready = TRUE;
					direct_join.posted_time = now;
					join_press_post(row, direct_join.controller);
					break;
				}
		}
	}
}

/* Direct Link's PASTE LINK fallback: the invite on the clipboard reached,
its game then in the list. A typed Direct IP address takes precedence. */
static boolean direct_link_from_clipboard(void)
{
	char text[TEXT_FIELD_LENGTH];
	char *link = text;
	size_t length;

	if (!platform_clipboard_get(text, sizeof(text)))
		text[0] = 0;
	while (*link == ' ' || *link == '\t' || *link == '\r' || *link == '\n')
		link++;
	for (length = strlen(link); length && (link[length - 1] == ' ' || link[length - 1] == '\t' ||
		link[length - 1] == '\r' || link[length - 1] == '\n'); length--)
		link[length - 1] = 0;
	if (!*link || !p2p_join_invite(link))
	{
		platform_log("menus: the clipboard has no invite link");
		return campaign_fail();
	}
	return TRUE;
}

static boolean direct_ip_connect(struct widget_instance *widget, struct event_record *event, short controller,
	boolean *widget_deleted)
{
	struct advertised_game *game;
	if (text_field.row) text_field_end(TRUE);
	if (direct_join.pending)
	{
		if ((uint32_t)((uint32_t)platform_real_milliseconds() - direct_join.start_time) >= HALO_DIRECT_IP_TIMEOUT)
			return direct_ip_fail(L"Unable to join the game.\r\nThe host did not answer.");
		if (!direct_join.ready) return TRUE;
		game = direct_ip_game();
		direct_ip_cancel();
		if (!game || !multiplayer_player(direct_join.controller))
			return direct_ip_fail(L"Unable to join the game.");
		return ui_widget_port_join_direct(widget, game, LOBBY_NAME, widget_deleted,
			direct_join.target.port) || direct_ip_fail(L"Unable to join the game.");
	}
	/* An empty address preserves PASTE LINK's existing invite behavior. */
	if (!*direct_address) return direct_link_from_clipboard();
	if (!halo_direct_ip_parse(direct_address, direct_port, &direct_join.target))
		return direct_ip_fail(L"Unable to join the game.\r\nCheck the address and port.");
	dispose_global_network_game_client();
	dispose_global_network_game_server();
	if (!ui_widget_port_browse(widget, event, widget_deleted))
		return direct_ip_fail(L"Unable to search for the game.");
	direct_join.controller = controller;
	direct_join.start_time = (uint32_t)platform_real_milliseconds();
	direct_join.pending = TRUE;
	direct_join.ready = FALSE;
	halo_direct_ip_probe_set(&direct_join.target);
	return TRUE;
}

/* OK and Back both restore the browser first. Re-find the game's identity:
rows and advertised-game slots can change while the warning is open. */
static boolean browser_join_big_finish(struct widget_instance *widget, boolean *widget_deleted, boolean confirmed)
{
	struct widget_instance *screen, *join;
	short controller = browser_join_big.controller;
	short index;

	/* (nothing to confirm: an invite opened Direct Link over the warning,
	which ended the browsing, and Back from there shows the warning again;
	either button leaves it for the browser, which starts afresh) */
	if (!browser_join_big.active)
	{
		ui_widget_port_go_back(widget);
		*widget_deleted = TRUE;
		return TRUE;
	}
	browser_join_big.returning = TRUE;
	ui_widget_port_go_back(widget);
	browser_join_big.returning = FALSE;
	browser_join_big.active = FALSE;
	*widget_deleted = TRUE;
	if (!confirmed)
		return TRUE;
	if (multiplayer.mode != browser_join_big.mode)
		return campaign_fail();
	/* (A on a row joins: the replay then runs on the screen) */
	screen = ui_widget_port_active_screen(0);
	join = screen;
	if (!join)
		return campaign_fail();
	browser_list.count = lobby_browser_games_read(lobby_browser.games);
	for (index = 0; index < browser_list.count; index++)
	{
		if (!memcmp(lobby_browser.games[index].identifier, browser_join_big.game.identifier,
			sizeof(browser_join_big.game.identifier)))
			break;
	}
	if (index == browser_list.count || browser_join_block(&lobby_browser.games[index]) != _browser_join_ok)
		return campaign_fail();
	browser_list.chosen = index;
	/* The flag belongs only to this replay; the next pick must ask again. */
	return list_detail_open(&browser_kind, join, controller, widget_deleted, TRUE);
}

/* "player profile save changes" (Settings' OK, the profile being edited):
saved if it has changes, as the Xbox's (the saving screen follows); if it
has none (the settings' own screens write theirs to config.toml as their OK
is chosen), editing ends and the previous screen comes back, as CANCEL
(the Xbox's called that a failure, and closed every screen) */
static boolean profile_save_changes(struct widget_instance *widget, boolean *widget_deleted)
{
	if (player_ui_edit_profile_is_dirty())
	{
		if (player_ui_save_profile())
			return TRUE;
		platform_log("menus: could not save the profile's changes");
		return campaign_fail();
	}
	player_ui_end_editing_profile();
	ui_play_audio_feedback_sound(SOUND_FORWARD);
	ui_widget_port_go_back(widget);
	*widget_deleted = TRUE;
	return TRUE;
}

/* "port pause end game" (the in-game pause menu's END GAME, the host's:
menu_tags.c's pause_patch): the game ends as its time limit would, its
players staying for the next (the carnage report, then the host's PICK GAME) */
static boolean pause_end_game(void)
{
	if (!global_network_game_server_get() || !game_engine_running())
		return campaign_fail();
	game_engine_end_game();
	return TRUE;
}

/* ---- the lobby: the game's players (up to the port's 128), its map and
gametype, the countdown */

static struct network_player *lobby_players[HALO_PORT_MAXIMUM_NETWORK_PLAYERS];
static short lobby_player_count;

/* debug.lobby_fake_players: made-up players for the roster, so its layout and scrolling can be screenshot the same each
time at any size. The roster only: no machine joins. Development builds only (host_development_hooks). */
static struct network_player lobby_fake_players[HALO_PORT_MAXIMUM_NETWORK_PLAYERS];

static short lobby_fake_players_fill(short start)
{
	short count, index;

	if (!host_development_hooks())
		return start;
	count = (short)PIN(config_integer("debug.lobby_fake_players"), 0, HALO_PORT_MAXIMUM_NETWORK_PLAYERS - start);
	for (index = 0; index < count; index++)
	{
		struct network_player *player = &lobby_fake_players[index];

		memset(player, 0, sizeof(*player));
		usnprintf(player->name, NUMBEROF(player->name) - 1, L"BOT %d", index + 1);
		/* (alternate teams; no machine, so never drawn as this machine's) */
		player->team_index = (char)(index % 2);
		player->machine_index = (char)NONE;
		lobby_players[start + index] = player;
	}
	return (short)(start + count);
}

/* split screen: up to 4 players on this machine. In the lobby, a controller
not playing presses START to join ("port lobby join"), then chooses a
profile (its screen, "port lobby player choose"). A player's B leaves the
game alone ("port lobby leave"; the machine's last leaves it). In game, a
player's pause menu's QUIT is theirs (the Xbox's "mp game player quit") */
static struct
{
	/* the controller choosing its profile, NONE if none */
	short controller;
} lobby_join = { NONE };

/* the client's player of the controller on this machine, NULL if none */
static struct network_player *lobby_local_player(short controller)
{
	void *client = global_network_game_client_get();
	struct network_game *game = client ? network_game_client_get_game(client) : NULL;
	short machine_index = network_game_client_get_local_machine_index();
	short index;

	for (index = 0; game && machine_index != NONE && index < HALO_PORT_MAXIMUM_NETWORK_PLAYERS; index++)
	{
		struct network_player *player = &game->players[index];

		if (network_player_is_valid(player) && (short)player->machine_index == machine_index &&
			(short)player->controller_index == controller)
		{
			return player;
		}
	}
	return NULL;
}

/* whether the controller plays (or is to: joined, not yet added) */
static boolean lobby_controller_playing(short controller)
{
	return player_ui_local_player_wants_to_play_multiplayer(controller) || lobby_local_player(controller);
}

/* this machine's players in the network game (or to be) */
static short lobby_local_player_count(void)
{
	short controller, count = 0;

	if (!global_network_game_client_get())
		return 0;
	for (controller = 0; controller < MAXIMUM_LOCAL_PLAYERS; controller++)
		count += lobby_controller_playing(controller) ? 1 : 0;
	return count;
}

/* the controller choosing its profile, NONE if none. The game can start, or the session end, with that screen still
open: the lobby is not come back to then, so the pick ends here, and does not count as a player of the level */
static short lobby_joining_controller(void)
{
	if (!main_menu_is_active() || !global_network_game_client_get())
		lobby_join.controller = NONE;
	return lobby_join.controller;
}

/* the players who picked a profile for a multiplayer game on this machine (split screen's profile screen, or a
network game's), before or without a lobby: each counts from its pick (A) until it backs out */
static short picked_local_player_count(void)
{
	short controller, count = 0;

	for (controller = 0; controller < MAXIMUM_LOCAL_PLAYERS; controller++)
		count += player_ui_local_player_wants_to_play_multiplayer(controller) ? 1 : 0;
	return count;
}

/* (d3d8_device.c) how many players take part on this machine, in a game or on
their way into one: the game's, the lobby's with one who is joining it, those
who picked a profile for a multiplayer game (from the pick: the Duo's cover
comes on with player 2's, host_duo_dual_decide), and campaign co-op's two once
the second has a controller */
short pc_menu_local_players(void)
{
	short lobby = (short)(lobby_local_player_count() + (lobby_joining_controller() != NONE ? 1 : 0));
	short game = players_port_local_player_count();
	short coop = player_spawn_count >= 2 && player_ui_get_single_player_local_player_controller(1) != NONE ?
		player_spawn_count : 0;

	lobby = MIN(lobby, MAXIMUM_LOCAL_PLAYERS);
	return MAX(MAX(MAX(game, lobby), coop), picked_local_player_count());
}

/* (xinput_sdl.c) whether this machine has, or is adding, a second player: co-op,
or split screen in a network game (a player who quit keeps their part of the
screen until the game ends). Then one gamepad is its own controller, not
sharing player 1's with the keyboard */
unsigned char pc_menu_split_players(void)
{
	return player_spawn_count >= 2 || lobby_joining_controller() != NONE ||
		lobby_local_player_count() >= 2 || players_port_local_player_count() >= 2;
}

/* the roster's scrolling, per panel (red or the free-for-all list 0, blue 1): the first entry it shows, whether a
player has scrolled it (until then it shows the column holding this machine's first player), and what the last
roster showed, so scrolling stops at the ends: whether the game has teams, each panel's entries (the ghost
included) and how many a panel shows at once */
static short lobby_scroll_first[2];
static boolean lobby_scrolled[2];
static boolean lobby_scroll_teams;
static short lobby_scroll_total[2];
static short lobby_scroll_cap = 1;

/* "port lobby open" (the lobby made, or come back to): no player being added */
static boolean lobby_join_reset(void)
{
	lobby_join.controller = NONE;
	lobby_scrolled[0] = lobby_scrolled[1] = FALSE;
	lobby_scroll_first[0] = lobby_scroll_first[1] = 0;
	return TRUE;
}

/* "port lobby join" (START): a controller not playing joins, choosing its
profile next (FALSE: no profile screen); a player's START does nothing */
static boolean lobby_join_start(short controller)
{
	void *client = global_network_game_client_get();
	struct network_game *game = client ? network_game_client_get_game(client) : NULL;
	short state_data;

	if (lobby_controller_playing(controller))
		return FALSE;
	if (!game || network_game_client_get_state(client, &state_data) != _client_state_pregame ||
		lobby_local_player_count() >= MAXIMUM_LOCAL_PLAYERS)
		return campaign_fail();
	if (lobby_player_count >= game->maximum_players)
	{
		display_error_text_deferred(L"The game is full.", NONE);
		return campaign_fail();
	}
	lobby_join.controller = controller;
	return TRUE;
}

/* "port lobby leave" (B): a player leaves the game, the machine's last
leaving it (TRUE: back from the lobby); a controller not playing cancels
its join */
static boolean lobby_leave(struct widget_instance *widget, struct event_record *event, short controller,
	boolean *widget_deleted)
{
	if (!lobby_controller_playing(controller))
	{
		lobby_join_reset();
		return FALSE;
	}
	return ui_widget_port_unjoin_player(widget, event, widget_deleted);
}

/* "port lobby player list initialize": on the joining controller's profile,
else the first no other player of this machine has */
static boolean lobby_player_list_initialize(struct widget_instance *list)
{
	short joining = lobby_joining_controller();
	long mine = joining != NONE ? player_ui_get_active_player_profile_index(joining) : NONE;
	short index, controller;

	profile_list_read(TRUE);
	profile_list.chosen = 0;
	for (index = profile_list.count - 1; index >= 0; index--)
	{
		boolean taken = FALSE;

		for (controller = 0; controller < MAXIMUM_LOCAL_PLAYERS; controller++)
		{
			taken |= controller != joining && lobby_controller_playing(controller) &&
				player_ui_get_active_player_profile_index(controller) == profile_list.indices[index];
		}
		if (!taken)
			profile_list.chosen = index;
	}
	for (index = 0; index < profile_list.count && mine != NONE; index++)
	{
		if (profile_list.indices[index] == mine)
			profile_list.chosen = index;
	}
	profile_list.first = (short)PIN(profile_list.chosen - PROFILE_ROWS / 2, 0,
		MAX(0, profile_list.count + 1 - PROFILE_ROWS));
	focus_row(list, (short)(profile_list.chosen - profile_list.first));
	return TRUE;
}

/* "port lobby player choose": the joining controller's player on the profile
chosen (the lobby's "net splitscreen prejoin players" adds them) */
static boolean lobby_player_choose(void)
{
	short controller = lobby_joining_controller();

	if (controller == NONE || profile_list.chosen >= profile_list.count ||
		!ui_widget_port_multiplayer_player(controller, profile_list.indices[profile_list.chosen]))
	{
		return campaign_fail();
	}
	return TRUE;
}

/* the lobby's panel's map: its picture and name */
static void lobby_map_show(struct widget_instance *description, char const *map_name)
{
	char const *const *names;
	short count = xbox_multiplayer_map_count(ui_widget_port_multiplayer_maps(&names, NULL)), map = 19, index;
	short level = campaign_level_of(map_name);
	struct widget_instance *widget;

	for (index = 0; !custom_edition_level_name(map_name) && index < count; index++)
	{
		/* (by scenario name, as map_display_name: the list holds scenario
		paths, a game's map is a path or just a name) */
		if (!_stricmp(scenario_name(names[index]), scenario_name(map_name)))
			map = index;
	}
	/* (a Custom Edition map's picture and name, multiplayer or campaign, by
	its display index, if this machine has it: custom_edition_maps.c) */
	if (custom_edition_level_name(map_name) && custom_edition_maps_display_index(map_name) != NONE)
		map = custom_edition_maps_display_index(map_name);
	/* (a network co-op game's level: its picture and name, sp_levels' and
	map_list's, in the place of the map's) */
	visible_set(named(description, "lobby_map_pic", 0), level == NONE);
	visible_set(named(description, "replay_level_right_pic", 0), level != NONE);
	visible_set(named(description, "replay_level_right_name", 0), level != NONE);
	{
		/* (once per change: the map string a game advertised and what it resolved to, for a lobby whose picture
		does not match its name) */
		static char logged_name[64];
		static short logged_map = -2;

		if (logged_map != map || strncmp(logged_name, map_name ? map_name : "", sizeof(logged_name) - 1))
		{
			logged_map = map;
			snprintf(logged_name, sizeof(logged_name), "%s", map_name ? map_name : "");
			platform_log("menus: lobby map '" HOST_LOG_PRIVATE "' -> picture and name index %d (campaign level %d, %d listed maps)",
				logged_name, map, level, count);
		}
	}
	/* (the map's own picture, else the unknown-map picture: one rule with the tile strip, halo_ui_map_art.h) */
	if ((widget = named(description, "lobby_map_pic", 0)) != NULL)
		ui_widget_port_map_picture_set(widget, map);
	if (level == NONE)
		return;
	if ((widget = named(description, "replay_level_right_pic", 0)) != NULL)
		widget->animation.current_frame_index = level;
	if ((widget = named(description, "replay_level_right_name", 0)) != NULL)
		widget->parameters.text_box.string_list_index = level;
}

/* "port lobby update": the K12 lobby. A game strip (the game's name, its gametype and map, its rules, the map's
picture; the status and join code at its right) over the roster: a red and a blue panel in a team game, one panel
of three columns in a free-for-all. A panel's players fill one wide column of 8 entries, then two narrow ones (16 a
team); this machine's players are drawn as theirs (white text in a plain entry, P1-P4 tags when it has several),
and a controller that could join gets a ghost entry. Every place comes
from menu_geometry.h's K12 block */
enum
{
	/* the entry bitmap's frames */
	_lobby_entry_plain,
	_lobby_entry_ghost,
	NUMBER_OF_LOBBY_ENTRY_FRAMES
};

/* the entry pools, one per entry width (xbox_menus.py defines each at its width, so an entry's frame and text take
it): the widths in k12_entry_widths()'s order (team, team column, free-for-all column) and each pool's size */
static short const lobby_entry_widths[] = { MENU_K12_TEAM_ENTRY_WIDTH, MENU_K12_TEAM_COLUMN_WIDTH, MENU_K12_FFA_COLUMN_WIDTH };
static short const lobby_entry_pools[] = { MENU_K12_TEAM_ENTRY_POOL, MENU_K12_TEAM_COLUMN_POOL, MENU_K12_FFA_POOL };

/* the pool of an entry width, or NONE */
static short lobby_entry_pool_index(short width)
{
	short index;

	for (index = 0; index < (short)NUMBEROF(lobby_entry_widths); index++)
	{
		if (lobby_entry_widths[index] == width)
			return index;
	}
	return NONE;
}

/* the pool's nth entry widget */
static struct widget_instance *lobby_entry_named(struct widget_instance *list, short pool, short nth)
{
	char entry_name[32];

	snprintf(entry_name, sizeof(entry_name), "lobby_entry_%d_%d", (int)lobby_entry_widths[pool], (int)nth);
	return named(list, entry_name, 0);
}

/* hides every pool's entries from its used count on (used: one count per pool, or NULL to hide them all) */
static void lobby_entries_hide(struct widget_instance *list, short const *used)
{
	short pool, nth;

	for (pool = 0; pool < (short)NUMBEROF(lobby_entry_pools); pool++)
	{
		for (nth = used ? used[pool] : 0; nth < lobby_entry_pools[pool]; nth++)
			visible_set(lobby_entry_named(list, pool, nth), FALSE);
	}
}

/* puts the width's pool's next entry (used counts each pool's placed entries) at x, y (the screen's 640x480), in the
frame, with the text (cut to fit); own: this machine's player, whose name is white (in the plain frame: an outline
would read as a focus moving between players). A text widget's color is its definition's, so the white name is the
entry's second text child, like a chip's selected caption */
static void lobby_entry_place(struct widget_instance *list, short *used, short x, short y, short width, short frame,
	boolean own, wchar_t const *text)
{
	wchar_t shown[ROW_TEXT_LENGTH];
	struct widget_instance *entry, *name, *mine;
	short pool = lobby_entry_pool_index(width);

	if (pool == NONE || used[pool] >= lobby_entry_pools[pool])
		return;
	if ((entry = lobby_entry_named(list, pool, used[pool]++)) == NULL)
		return;
	entry->horizontal_offset = x;
	entry->vertical_offset = y;
	entry->animation.current_frame_index = frame;
	visible_set(entry, TRUE);
	name = named(entry, "name", 0);
	mine = named(entry, "mine", 0);
	ustrncpy(shown, text, NUMBEROF(shown) - 1);
	shown[NUMBEROF(shown) - 1] = 0;
	if (name)
		ui_widget_port_text_ellipsize_within(name, shown, (short)NUMBEROF(shown),
			(short)(width - 2 * MENU_K12_ENTRY_INSET));
	text_set(name, own ? L"" : shown);
	text_set(mine, own ? shown : L"");
	visible_set(name, !own);
	visible_set(mine, own);
}

/* a panel's nth entry's place and width: one wide column up to 8 entries, then two narrow ones, filled down first
(a team panel at panel_x); the free-for-all panel's three columns */
static void lobby_entry_cell(boolean teams, short panel_x, short count, short nth, short *x, short *y, short *width)
{
	short row = (short)(nth % MENU_K12_ENTRY_ROWS), column = (short)(nth / MENU_K12_ENTRY_ROWS);

	*y = (short)(MENU_K12_ENTRY_TOP + row * MENU_K12_ENTRY_PITCH);
	if (!teams)
	{
		*width = MENU_K12_FFA_COLUMN_WIDTH;
		*x = (short)(MENU_K12_LEFT + MENU_K12_ENTRY_INSET + column * (MENU_K12_FFA_COLUMN_WIDTH + MENU_K12_FFA_COLUMN_GAP));
	}
	else if (count <= MENU_K12_ENTRY_ROWS)
	{
		*width = MENU_K12_TEAM_ENTRY_WIDTH;
		*x = (short)(panel_x + MENU_K12_ENTRY_INSET);
	}
	else
	{
		*width = MENU_K12_TEAM_COLUMN_WIDTH;
		*x = (short)(panel_x + MENU_K12_ENTRY_INSET + column * (MENU_K12_TEAM_COLUMN_WIDTH + MENU_K12_COLUMN_GAP));
	}
}

/* shows the tag in the slot at the right end of an entry, with the label */
static void lobby_tag_place(struct widget_instance *list, short slot, short x, short y, short width,
	wchar_t const *label)
{
	char tag_name[16];
	struct widget_instance *tag;

	snprintf(tag_name, sizeof(tag_name), "lobby_tag_%d", slot);
	if ((tag = named(list, tag_name, 0)) == NULL)
		return;
	tag->horizontal_offset = (short)(x + width - MENU_K12_TAG_GAP - MENU_K12_TAG_WIDTH);
	tag->vertical_offset = (short)(y + (MENU_K12_ENTRY_HEIGHT - MENU_K12_TAG_HEIGHT) / 2);
	text_set(named(tag, "label", 0), label);
	visible_set(tag, TRUE);
}

/* shows a pointer beside an own entry in a team game, toward the other team (the team it moves to) */
static void lobby_pointer_place(struct widget_instance *list, boolean right, short x, short y, short width)
{
	struct widget_instance *pointer = named(list, right ? "lobby_pointer_right" : "lobby_pointer_left", 0);

	if (!pointer)
		return;
	pointer->horizontal_offset = (short)(right ? x + width + 1 : x - MENU_K12_POINTER_WIDTH - 1);
	pointer->vertical_offset = (short)(y + (MENU_K12_ENTRY_HEIGHT - MENU_K12_POINTER_HEIGHT) / 2);
	visible_set(pointer, TRUE);
}

/* the first entry a roster panel shows: a panel scrolls a column (MENU_K12_ENTRY_ROWS entries) at a time, so the
offset is clamped to a column boundary from 0 to the last column whose window still reaches the panel's last
entry (total: the panel's entries; cap: how many it shows at once) */
static short lobby_roster_first(short total, short cap, short offset)
{
	short last = 0;

	if (total > cap)
		last = (short)((total - cap + MENU_K12_ENTRY_ROWS - 1) / MENU_K12_ENTRY_ROWS * MENU_K12_ENTRY_ROWS);
	if (offset > last)
		offset = last;
	if (offset < 0)
		offset = 0;
	return (short)(offset / MENU_K12_ENTRY_ROWS * MENU_K12_ENTRY_ROWS);
}

/* one roster entry, wherever its player comes from: a network game's player in the lobby, or, before joining a game
under way, a player the Delta List names or a split screen player joining from this machine */
struct lobby_roster_entry
{
	/* the panel: 0 red (or the free-for-all list), 1 blue */
	short team;
	/* this machine's (white text; a P1-P4 tag when it has several; the team pointer) */
	boolean own;
	/* an own entry's controller, for its tag */
	short controller;
	wchar_t name[16];
};

/* sets an entry's name from a name buffer that may be full without a terminator */
static void lobby_roster_name_set(struct lobby_roster_entry *entry, wchar_t const *name, size_t name_count)
{
	size_t count = name_count < NUMBEROF(entry->name) - 1 ? name_count : NUMBEROF(entry->name) - 1;

	ustrncpy(entry->name, name, count);
	entry->name[count] = 0;
}

/* draws a roster: its panels, titles, entries, tags, pointers and the ghost entry (teams: the red and blue panels,
else the free-for-all one; local_count: this machine's players; pointers: own entries get the team pointer) */
static void lobby_roster_draw(struct widget_instance *list, struct lobby_roster_entry const *entries, short count,
	boolean teams, short local_count, boolean pointers)
{
	short team_count[2] = { 0, 0 }, seen[2] = { 0, 0 }, own_slot[2] = { NONE, NONE }, first[2], total[2];
	short used[NUMBEROF(lobby_entry_pools)] = { 0 }, tags = 0, index, controller, panel;
	boolean ghost = FALSE, left_pointer = FALSE, right_pointer = FALSE;
	wchar_t title[ROW_TEXT_LENGTH];
	short cap = teams ? 2 * MENU_K12_ENTRY_ROWS : MENU_K12_FFA_COLUMNS * MENU_K12_ENTRY_ROWS;

	pointers = pointers && teams && halo_menu_pointer_controls() == 0;
	for (index = 0; index < count; index++)
	{
		short team = (short)(teams && entries[index].team == 1);

		if (own_slot[team] == NONE && entries[index].own)
			own_slot[team] = team_count[team];
		team_count[team]++;
	}
	if (local_count < MAXIMUM_LOCAL_PLAYERS)
	{
		for (controller = 0; !ghost && controller < MAXIMUM_LOCAL_PLAYERS; controller++)
			ghost = input_has_gamepad(controller) && !lobby_controller_playing(controller);
	}
	/* (the ghost entry is red's last, or the free-for-all list's) */
	total[0] = (short)(team_count[0] + (ghost ? 1 : 0));
	total[1] = team_count[1];
	for (panel = 0; panel < 2; panel++)
	{
		short offset = lobby_scrolled[panel] ? lobby_scroll_first[panel] :
			own_slot[panel] == NONE ? 0 : (short)(own_slot[panel] / MENU_K12_ENTRY_ROWS * MENU_K12_ENTRY_ROWS);

		first[panel] = lobby_roster_first(total[panel], cap, offset);
		lobby_scroll_first[panel] = first[panel];
		lobby_scroll_total[panel] = total[panel];
	}
	lobby_scroll_teams = teams;
	lobby_scroll_cap = cap;
	visible_set(named(list, "lobby_red_panel", 0), teams);
	visible_set(named(list, "lobby_blue_panel", 0), teams);
	/* (the team switch targets, the lobby's alone: the pre-join lobby has none) */
	visible_set(named(list, "lobby_red_switch", 0), teams);
	visible_set(named(list, "lobby_blue_switch", 0), teams);
	visible_set(named(list, "lobby_ffa_panel", 0), !teams);
	if (teams)
	{
		usnprintf(title, NUMBEROF(title) - 1, L"RED TEAM  %d", team_count[0]);
		title[NUMBEROF(title) - 1] = 0;
		text_set(named(list, "lobby_red_title", 0), title);
		usnprintf(title, NUMBEROF(title) - 1, L"BLUE TEAM  %d", team_count[1]);
		title[NUMBEROF(title) - 1] = 0;
		text_set(named(list, "lobby_blue_title", 0), title);
	}
	else
	{
		usnprintf(title, NUMBEROF(title) - 1, L"PLAYERS  %d", team_count[0]);
		title[NUMBEROF(title) - 1] = 0;
		text_set(named(list, "lobby_ffa_title", 0), title);
	}
	for (index = 0; index < count; index++)
	{
		struct lobby_roster_entry const *entry = &entries[index];
		short team = (short)(teams && entry->team == 1);
		short panel_x = team ? MENU_K12_BLUE_X : MENU_K12_RED_X;
		short slot = seen[team]++;
		short x, y, width;

		/* (entries scrolled out of the panel's window are not shown) */
		if (slot < first[team] || slot >= first[team] + cap)
			continue;
		lobby_entry_cell(teams, panel_x, total[team], (short)(slot - first[team]), &x, &y, &width);
		lobby_entry_place(list, used, x, y, width, _lobby_entry_plain, entry->own, entry->name);
		if (!entry->own)
			continue;
		if (local_count >= 2 && tags < MENU_K12_TAG_POOL)
		{
			wchar_t label[4];

			usnprintf(label, NUMBEROF(label) - 1, L"P%d", (int)entry->controller + 1);
			label[NUMBEROF(label) - 1] = 0;
			lobby_tag_place(list, tags++, x, y, width, label);
		}
		if (pointers && !team && !right_pointer)
		{
			lobby_pointer_place(list, TRUE, x, y, width);
			right_pointer = TRUE;
		}
		else if (pointers && team && !left_pointer)
		{
			lobby_pointer_place(list, FALSE, x, y, width);
			left_pointer = TRUE;
		}
	}
	if (ghost && team_count[0] >= first[0] && team_count[0] < first[0] + cap)
	{
		short x, y, width;

		lobby_entry_cell(teams, MENU_K12_RED_X, total[0], (short)(team_count[0] - first[0]), &x, &y, &width);
		lobby_entry_place(list, used, x, y, width, _lobby_entry_ghost, FALSE, L"Another player can join here");
	}
	lobby_entries_hide(list, used);
	for (; tags < MENU_K12_TAG_POOL; tags++)
	{
		char tag_name[16];

		snprintf(tag_name, sizeof(tag_name), "lobby_tag_%d", tags);
		visible_set(named(list, tag_name, 0), FALSE);
	}
	if (!right_pointer)
		visible_set(named(list, "lobby_pointer_right", 0), FALSE);
	if (!left_pointer)
		visible_set(named(list, "lobby_pointer_left", 0), FALSE);
}

/* the lobby's roster: the network game's players (lobby_players), this machine's drawn as its own */
static void lobby_roster_show(struct widget_instance *list, struct network_game *game)
{
	static struct lobby_roster_entry entries[HALO_PORT_MAXIMUM_NETWORK_PLAYERS];
	boolean teams = game->variant.universal_variant.teams != 0;
	short machine_index = network_game_client_get_local_machine_index();
	short index;

	for (index = 0; index < lobby_player_count && index < (short)NUMBEROF(entries); index++)
	{
		struct network_player const *player = lobby_players[index];
		struct lobby_roster_entry *entry = &entries[index];

		entry->team = (short)(player->team_index == 1);
		entry->own = machine_index != NONE && (short)player->machine_index == machine_index;
		entry->controller = (short)player->controller_index;
		lobby_roster_name_set(entry, player->name, NUMBEROF(player->name));
	}
	lobby_roster_draw(list, entries, index, teams, lobby_local_player_count(), TRUE);
}

/* "port lobby update" */
static void lobby_update(struct widget_instance *list)
{
	struct widget_instance *screen = screen_of(list);
	void *client = global_network_game_client_get();
	struct network_game *game = client ? network_game_client_get_game(client) : NULL;
	short state_data, state = client ? network_game_client_get_state(client, &state_data) : NONE;
	boolean ready = game != NULL && state >= _client_state_pregame;
	boolean host = global_network_game_server_get() != NULL;
	wchar_t text[LOBBY_TEXT_LENGTH];
	char code[16];
	short index;
	static char const *const game_widgets[] = { "lobby_strip", "lobby_name", "lobby_mode", "lobby_rules",
		"lobby_map_pic", "replay_level_right_pic", "lobby_red_panel", "lobby_blue_panel", "lobby_ffa_panel",
		"lobby_red_switch", "lobby_blue_switch" };

	lobby_player_count = 0;
	for (index = 0; ready && index < HALO_PORT_MAXIMUM_NETWORK_PLAYERS; index++)
	{
		if (network_player_is_valid(&game->players[index]))
			lobby_players[lobby_player_count++] = &game->players[index];
	}
	lobby_player_count = lobby_fake_players_fill(lobby_player_count);
	/* (a client neither invites nor starts) */
	ui_widget_port_bar_hide(screen, _gamepad_analog_button_y, !host);
	ui_widget_port_bar_hide(screen, _gamepad_analog_button_a, !host);
	if (!ready)
	{
		for (index = 0; index < (short)NUMBEROF(game_widgets); index++)
			visible_set(named(list, game_widgets[index], 0), FALSE);
		lobby_entries_hide(list, NULL);
		for (index = 0; index < MENU_K12_TAG_POOL; index++)
		{
			char tag_name[16];

			snprintf(tag_name, sizeof(tag_name), "lobby_tag_%d", index);
			visible_set(named(list, tag_name, 0), FALSE);
		}
		visible_set(named(list, "lobby_pointer_left", 0), FALSE);
		visible_set(named(list, "lobby_pointer_right", 0), FALSE);
		visible_set(named(list, "lobby_code", 0), FALSE);
		text_set(named(list, "lobby_status", 0), HOST_GAME_WAIT_TEXT);
		return;
	}
	for (index = 0; index < 4; index++)
		visible_set(named(list, game_widgets[index], 0), TRUE);
	lobby_map_show(list, game->map.name);
	{
		wchar_t gametype[NUMBEROF(game->variant.human_readable_game_description) + 1];
		wchar_t map[ROW_TEXT_LENGTH];

		ustrncpy(gametype, game->variant.human_readable_game_description, NUMBEROF(gametype) - 1);
		gametype[NUMBEROF(gametype) - 1] = 0;
		text_set(named(list, "lobby_name", 0), gametype);
		map[0] = 0;
		map_display_name(game->map.name, map);
		usnprintf(text, NUMBEROF(text) - 1, L"%s \x00B7 %s", engine_names[PIN(game->variant.game_engine_index, 0, 5)],
			map);
		text[NUMBEROF(text) - 1] = 0;
		text_set_length(named(list, "lobby_mode", 0), text, LOBBY_TEXT_LENGTH);
		usnprintf(text, NUMBEROF(text) - 1, L"%s \x00B7 %d of %d players",
			game->variant.universal_variant.teams ? L"Teams" : L"Free for all", lobby_player_count,
			game->maximum_players);
		text[NUMBEROF(text) - 1] = 0;
		text_set_length(named(list, "lobby_rules", 0), text, LOBBY_TEXT_LENGTH);
	}
	{
		short seconds = network_game_client_get_seconds_to_game_start(client);

		if (seconds > 0)
			usnprintf(text, NUMBEROF(text) - 1, L"Starting in %d", seconds);
		else
			usnprintf(text, NUMBEROF(text) - 1, L"%s", game->machine_count < 2 ? L"Waiting for players" :
				host ? L"Ready to start" : L"Waiting for the host");
		text[NUMBEROF(text) - 1] = 0;
		text_set_length(named(list, "lobby_status", 0), text, LOBBY_TEXT_LENGTH);
	}
	/* (the join code, which friends type under Join Game > Direct Link; an invite reaches no one without a broker,
	said in its place until one is reached) */
	if (host && p2p_host_code(code, sizeof(code)))
	{
		if (p2p_servers_status() == HALO_INTERNET_SERVERS_UNREACHABLE)
			usnprintf(text, NUMBEROF(text) - 1, L"No matchmaking servers: invites won't work");
		else
			usnprintf(text, NUMBEROF(text) - 1, L"JOIN CODE %hs", code);
		text[NUMBEROF(text) - 1] = 0;
		text_set_length(named(list, "lobby_code", 0), text, LOBBY_TEXT_LENGTH);
		visible_set(named(list, "lobby_code", 0), TRUE);
	}
	else
		visible_set(named(list, "lobby_code", 0), FALSE);
	lobby_roster_show(list, game);
}

/* "port lobby scroll up" / "port lobby scroll down" (direction -1 / 1: up, the stick, the wheel, a finger's drag):
the roster scrolls back or on. A pointer scrolls the panel it is over a column at a time. Without a pointer, a team
game's two panels scroll together a page at a time, so a controller or the keyboard reaches every player on both
teams; the free-for-all panel steps a column */
static boolean lobby_scroll(short controller, short direction)
{
	short panel = 0, last_panel = 0, step = MENU_K12_ENTRY_ROWS;

	(void)controller;
	if (lobby_scroll_teams && halo_menu_pointer_controls() != 0)
		panel = last_panel = (short)(ui_widget_port_pointer_x() >= MENU_K12_BLUE_X);
	else if (lobby_scroll_teams)
	{
		last_panel = 1;
		step = lobby_scroll_cap;
	}
	for (; panel <= last_panel; panel++)
	{
		lobby_scrolled[panel] = TRUE;
		lobby_scroll_first[panel] = lobby_roster_first(lobby_scroll_total[panel], lobby_scroll_cap,
			(short)(lobby_scroll_first[panel] + direction * step));
	}
	return TRUE;
}

/* "port lobby team left" / "port lobby team right": the controller's player moves to the red (0) or blue (1) team */
static boolean lobby_team_set(short controller, short team)
{
	struct network_player *player = lobby_local_player(controller);
	struct network_player copy;

	if (!player)
		return FALSE;
	copy = *player;
	copy.team_index = (char)team;
	if (!network_game_client_update_local_player_data(global_network_game_client_get(), &copy))
		platform_log("menus: lobby: failed to update controller %d's team", controller);
	return TRUE;
}

/* ---- an in-progress game's lobby, before joining it (the browser's rows of
games under way whose listing names their players: Delta's roster): what its
advertisement tells, its players in the lobby's roster panels with this
machine's joining them, JOIN GAME. Shown only with players to show
(prejoin_open_or_join): a game under way with none known is joined at once.
Split screen players join here as in the lobby (lobby_join), for the game
starts at once for a machine that joins it: player 1 as it opens, the others
with START */

/* the previewed game, found again among the client's (NULL: gone) */
static struct advertised_game *preview_game(void)
{
	void *client = global_network_game_client_get();
	struct advertised_game *games = client ? network_game_client_get_available_games(client) : NULL;
	short index;

	if (prejoin_fake.active &&
		!csmemcmp(prejoin_fake.game.key_id, multiplayer.preview_key_id, sizeof(multiplayer.preview_key_id)) &&
		!csmemcmp(prejoin_fake.game.xnaddr, multiplayer.preview_xnaddr, sizeof(multiplayer.preview_xnaddr)))
	{
		return &prejoin_fake.game;
	}

	for (index = 0; games && index < MAXIMUM_ADVERTISED_GAMES; index++)
	{
		if (network_game_client_advertised_game_is_valid(&games[index]) &&
			!csmemcmp(games[index].key_id, multiplayer.preview_key_id, sizeof(multiplayer.preview_key_id)) &&
			!csmemcmp(games[index].xnaddr, multiplayer.preview_xnaddr, sizeof(multiplayer.preview_xnaddr)))
		{
			return &games[index];
		}
	}
	return NULL;
}

/* the pre-join roster: the listing's players (multiplayer.preview_roster)
then this machine's joining them, each on the smaller team in a team game;
returns the count. Teams show when a listed player has one (Delta's -1: none) */
static short preview_roster_entries(struct lobby_roster_entry *entries, short size, boolean *teams)
{
	short count = 0, team_counts[2] = {0, 0};
	short index, controller;

	*teams = FALSE;
	for (index = 0; index < multiplayer.preview_roster_count && index < P2P_LISTING_MAXIMUM_ROSTER; index++)
		*teams = *teams || multiplayer.preview_roster[index].team >= 0;
	for (index = 0; index < multiplayer.preview_roster_count && index < P2P_LISTING_MAXIMUM_ROSTER && count < size; index++)
	{
		struct p2p_roster_player const *listed = &multiplayer.preview_roster[index];
		struct lobby_roster_entry *entry = &entries[count++];
		wchar_t name[NUMBEROF(listed->name)];
		short letter;

		/* (listed names are validated ASCII, terminated: delta_list.c) */
		for (letter = 0; letter < (short)NUMBEROF(name) - 1 && listed->name[letter]; letter++)
			name[letter] = (wchar_t)(unsigned char)listed->name[letter];
		name[letter] = 0;
		entry->team = (short)(*teams && (listed->team & 1));
		entry->own = FALSE;
		entry->controller = NONE;
		lobby_roster_name_set(entry, name, NUMBEROF(name));
		team_counts[entry->team]++;
	}
	for (controller = 0; controller < MAXIMUM_LOCAL_PLAYERS && count < size; controller++)
	{
		struct lobby_roster_entry *entry;
		struct player_profile profile;

		if (!lobby_controller_playing(controller))
			continue;
		entry = &entries[count++];
		player_ui_get_active_player_profile(controller, &profile);
		entry->team = (short)(*teams && team_counts[1] < team_counts[0]);
		entry->own = TRUE;
		entry->controller = controller;
		lobby_roster_name_set(entry, profile.player_name, NUMBEROF(profile.player_name));
		team_counts[entry->team]++;
	}
	return count;
}

/* "port lobby preview update": the strip, and the roster panels with the
game's listed players and this machine's joining them */
static void preview_update(struct widget_instance *list)
{
	static struct lobby_roster_entry entries[P2P_LISTING_MAXIMUM_ROSTER + MAXIMUM_LOCAL_PLAYERS];
	boolean teams;
	short count = preview_roster_entries(entries, (short)NUMBEROF(entries), &teams);
	struct advertised_game *game = preview_game();
	wchar_t text[LOBBY_TEXT_LENGTH];

	lobby_roster_draw(list, entries, count, teams, lobby_local_player_count(), FALSE);

	if (game)
	{
		wchar_t type[ROW_TEXT_LENGTH], map[ROW_TEXT_LENGTH];

		lobby_map_show(list, game->map_name);
		ustrncpy(text, game->game_name, NUMBEROF(game->game_name));
		text[NUMBEROF(game->game_name)] = 0;
		text_set_length(named(list, "preview_name", 0), text, LOBBY_TEXT_LENGTH);
		advertised_game_type_text(game, type, NUMBEROF(type));
		map_display_name(game->map_name, map);
		usnprintf(text, NUMBEROF(text) - 1, L"%s · %s", type, map);
		text[NUMBEROF(text) - 1] = 0;
		text_set_length(named(list, "preview_mode", 0), text, LOBBY_TEXT_LENGTH);
		usnprintf(text, NUMBEROF(text) - 1, L"%d of %d players, on %d %s",
			game->player_count, game->maximum_player_count, game->machine_count,
			game->machine_count == 1 ? L"machine" : L"machines");
		text[NUMBEROF(text) - 1] = 0;
		text_set_length(named(list, "preview_rules", 0), text, LOBBY_TEXT_LENGTH);
		usnprintf(text, NUMBEROF(text) - 1, L"%s",
			game->open ? L"Ready to join" : L"Can't join: it is loading, over or full");
	}
	else
	{
		text_set_length(named(list, "preview_name", 0), L"", LOBBY_TEXT_LENGTH);
		text_set_length(named(list, "preview_mode", 0), L"", LOBBY_TEXT_LENGTH);
		text_set_length(named(list, "preview_rules", 0), L"", LOBBY_TEXT_LENGTH);
		usnprintf(text, NUMBEROF(text) - 1, L"The game is gone.");
	}
	text[NUMBEROF(text) - 1] = 0;
	text_set_length(named(list, "preview_status", 0), text, LOBBY_TEXT_LENGTH);
	ui_widget_port_bar_dim(screen_of(list), _gamepad_analog_button_a, !game || !game->open);
}

/* "port lobby preview add" (START): as the lobby's ("port lobby join"), a
controller not joining chooses its profile, to join with the others */
static boolean preview_add(short controller)
{
	struct advertised_game *game = preview_game();
	short count = lobby_local_player_count();

	if (lobby_controller_playing(controller))
		return FALSE;
	if (!game || !game->open || count >= MAXIMUM_LOCAL_PLAYERS)
		return campaign_fail();
	if (game->player_count + count >= game->maximum_player_count)
	{
		display_error_text_deferred(L"The game is full.", NONE);
		return campaign_fail();
	}
	lobby_join.controller = controller;
	return TRUE;
}

/* "port lobby preview leave" (B): a joining player stays out, the last of
them backing out (TRUE); a controller not joining cancels a profile pick
under way, else backs out for them all (the game is not joined yet: none
is kept here) */
static boolean preview_leave(short controller)
{
	short index;

	if (!lobby_controller_playing(controller))
	{
		if (lobby_joining_controller() != NONE)
		{
			lobby_join_reset();
			return FALSE;
		}
		for (index = 0; index < MAXIMUM_LOCAL_PLAYERS; index++)
			player_ui_local_player_left_multiplayer_game(index);
		return TRUE;
	}
	player_ui_local_player_left_multiplayer_game(controller);
	return lobby_local_player_count() == 0;
}

/* "port lobby preview join": with the players joining from here (player 1,
as the preview opened, and those added), whom the lobby asks the host for
all at once ("net splitscreen prejoin players"): it starts the machine in
the game once it has them all */
static boolean preview_join(struct widget_instance *widget, short controller, boolean *widget_deleted)
{
	struct advertised_game *game = preview_game();

	/* (a fake game has no host to join: prejoin_fake) */
	if (!game || !game->open || prejoin_fake_game(game))
		return campaign_fail();
	if (!lobby_local_player_count() && !multiplayer_player(controller))
		return FALSE;
	return ui_widget_port_join(widget, game, LOBBY_NAME, widget_deleted);
}

/* ---- the gametype editor: Edit Gametypes' list (the built-in gametypes
and those saved), the gametype being edited (player_ui's) or Server Setup's
(a copy of the game's gametype), its options' screens: each option a
spinner, found by its name (the PC version's screens put them in another
order than the Xbox's, whose functions of the same names walk them by
place) */

boolean ui_widget_port_gametype_edit_begin(long profile_index);
boolean ui_widget_port_gametype_save(struct widget_instance *widget, boolean *widget_deleted);
boolean ui_widget_port_game_variant_set(struct game_variant *variant, struct game_variant_options const *options);
boolean ui_widget_port_gametype_delete(long profile_index);
boolean ui_widget_port_delete_request(void);
boolean ui_widget_port_delete_finish(struct widget_instance *widget, boolean *widget_deleted);

#define GAMETYPE_EDIT_ROWS 11

static struct
{
	/* the list's */
	long gametypes[MAXIMUM_GAMETYPES];
	short count, first, chosen;
	boolean stale;
	long deleting;
	/* Server Setup's copy of the game's gametype, edited in place of
	player_ui's (setup) */
	boolean setup;
	struct game_variant setup_variant;
	struct game_variant_options setup_options;
	/* the vehicle screen's side shown */
	short vehicle_side;
} gametype_edit = { { 0 }, 0, 0, 0, TRUE, NONE, FALSE };

/* The stock Xbox editor's handlers also edit this game's copy in setup mode. */
boolean pc_menu_gametype_setup_active(void)
{
	return gametype_edit.setup;
}

static struct game_variant *edit_variant(void)
{
	return gametype_edit.setup ? &gametype_edit.setup_variant : player_ui_get_edit_playlist_profile();
}

static struct game_variant_options *edit_options(void)
{
	return gametype_edit.setup ? &gametype_edit.setup_options : player_ui_get_edit_playlist_options();
}

enum
{
	_option_long,		/* a long of the variant */
	_option_byte,		/* a byte of the variant */
	_option_flag,		/* a bit of the variant's flags (argument), set by value 1 */
	_option_health,		/* the variant's health, tenths */
	_option_short,		/* a short of the options */
	_option_option_byte,	/* a byte of the options */
	_option_radar,		/* the options' radar players, and the variant's flag */
	_option_spawn		/* STARTING EQUIPMENT: 0 CUSTOM (the map's own), 1 GENERIC, 2 AS SPECIFIED (a loadout) */
};

struct gametype_option
{
	char const *spinner;
	short kind;
	short offset;
	unsigned long argument;
	short count;
	long values[16];
};

#define VARIANT_FIELD(field) (short)offsetof(struct game_variant, field)
#define OPTIONS_FIELD(field) (short)offsetof(struct game_variant_options, field)
#define TIME_LIMITS { 0, 10, 15, 20, 25, 30, 45 }

static struct gametype_option const gametype_options[] =
{
	/* player options */
	{ "number_of_lives_spinner", _option_long, VARIANT_FIELD(universal_variant.lives), 0, 4, { 0, 1, 3, 5 } },
	{ "maximum_health_spinner", _option_health, 0, 0, 6, { 5, 10, 15, 20, 30, 40 } },
	{ "shields_spinner", _option_flag, 0, FLAG(_game_variant_no_shields_bit), 2, { 0, 1 } },
	{ "respawn_time_spinner", _option_long, VARIANT_FIELD(universal_variant.respawn_time), 0, 4, { 0, 150, 300, 450 } },
	{ "respawn_time_growth_spinner", _option_long, VARIANT_FIELD(universal_variant.respawn_time_growth), 0, 4,
		{ 0, 150, 300, 450 } },
	{ "odd_man_out_spinner", _option_byte, VARIANT_FIELD(universal_variant.odd_man_out), 0, 2, { 1, 0 } },
	{ "invisible_players_spinner", _option_flag, 0, FLAG(_game_variant_always_invisible_bit), 2, { 1, 0 } },
	{ "suicide_penalty_spinner", _option_long, VARIANT_FIELD(universal_variant.suicide_penalty), 0, 4,
		{ 0, 150, 300, 450 } },
	/* item options (weapon sets: the PC's list, then the Xbox's NO GRENADES) */
	{ "item_options_infinite_grenades_spinner", _option_flag, 0, FLAG(_game_variant_infinite_grenades_bit), 2,
		{ 1, 0 } },
	{ "item_options_weapon_set_spinner", _option_long, VARIANT_FIELD(universal_variant.weapon_set), 0, 14,
		{ 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 10 } },
	/* (the map's starting equipment, the generic one, or a custom loadout: Starting Equipment and Loadout in one) */
	{ "spawn_weapons_spinner", _option_spawn, 0, 0, 3, { 0, 1, 2 } },
	{ "map_weapons_spinner", _option_option_byte, OPTIONS_FIELD(no_map_weapons), 0, 2, { 0, 1 } },
	/* (a custom loadout's two weapons per player) */
	{ "primary_weapon_spinner", _option_option_byte, OPTIONS_FIELD(primary_weapon), 0, NUMBER_OF_LOADOUT_WEAPONS,
		{ 0, 1, 2, 3, 4, 5, 6, 7, 8, 9 } },
	{ "secondary_weapon_spinner", _option_option_byte, OPTIONS_FIELD(secondary_weapon), 0, NUMBER_OF_LOADOUT_WEAPONS,
		{ 0, 1, 2, 3, 4, 5, 6, 7, 8, 9 } },
	/* indicator options */
	{ "indicator_options_radar display_spinner", _option_long, VARIANT_FIELD(universal_variant.goal_radar), 0, 3,
		{ 0, 1, 2 } },
	{ "indicator_options_players_on_radar_spinner", _option_radar, OPTIONS_FIELD(radar_players), 0, 3,
		{ _radar_players_all, _radar_players_friends, _radar_players_none } },
	{ "indicator_options_friends_on_screen_spinner", _option_flag, 0, FLAG(_game_variant_allow_friendly_navpoints_bit),
		2, { 1, 0 } },
	/* capture the flag */
	{ "assault_spinner", _option_byte, VARIANT_FIELD(game_engine_variant.ctf.assault), 0, 2, { 1, 0 } },
	{ "single_flag_spinner", _option_long, VARIANT_FIELD(game_engine_variant.ctf.single_flag_time), 0, 6,
		{ 0, 1800, 3600, 5400, 9000, 18000 } },
	{ "flag_must_reset_spinner", _option_byte, VARIANT_FIELD(game_engine_variant.ctf.flag_must_reset), 0, 2,
		{ 1, 0 } },
	{ "flag_at_home_spinner", _option_byte, VARIANT_FIELD(game_engine_variant.ctf.flag_at_home_to_score), 0, 2,
		{ 1, 0 } },
	{ "captures_to_win_spinner", _option_long, VARIANT_FIELD(universal_variant.score_to_win), 0, 5,
		{ 1, 3, 5, 10, 15 } },
	{ "time_limit_spinner", _option_short, OPTIONS_FIELD(time_limit), 0, 7, TIME_LIMITS },
	/* king of the hill */
	{ "koth_moving_hill_spinner", _option_byte, VARIANT_FIELD(game_engine_variant.king.moving_hill), 0, 2, { 1, 0 } },
	{ "koth_score_to_win_spinner", _option_long, VARIANT_FIELD(universal_variant.score_to_win), 0, 5,
		{ 1, 2, 5, 10, 15 } },
	{ "koth_team_play_spinner", _option_byte, VARIANT_FIELD(universal_variant.teams), 0, 2, { 1, 0 } },
	/* oddball */
	{ "trait_with_ball_spinner", _option_long, VARIANT_FIELD(game_engine_variant.oddball.trait_with_ball), 0, 4,
		{ 0, 1, 2, 3 } },
	{ "trait_without_ball_spinner", _option_long, VARIANT_FIELD(game_engine_variant.oddball.trait_without_ball), 0, 4,
		{ 0, 1, 2, 3 } },
	{ "speed_with_ball_spinner", _option_long, VARIANT_FIELD(game_engine_variant.oddball.speed_with_ball), 0, 3,
		{ 1, 0, 2 } },
	{ "ball_type_spinner", _option_long, VARIANT_FIELD(game_engine_variant.oddball.oddball_ball_type), 0, 3,
		{ 0, 1, 2 } },
	{ "random_start_spinner", _option_byte, VARIANT_FIELD(game_engine_variant.oddball.random_start), 0, 2, { 1, 0 } },
	{ "ball_spawn_count_spinner", _option_long, VARIANT_FIELD(game_engine_variant.oddball.ball_spawn_count), 0, 16,
		{ 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16 } },
	{ "score_to_win_spinner", _option_long, VARIANT_FIELD(universal_variant.score_to_win), 0, 5, { 1, 2, 5, 10, 15 } },
	/* (Slayer's, Oddball's and Race's) */
	{ "team_play_spinner", _option_byte, VARIANT_FIELD(universal_variant.teams), 0, 2, { 1, 0 } },
	/* race */
	{ "team_scoring_spinner", _option_long, VARIANT_FIELD(game_engine_variant.race.team_scoring), 0, 3, { 0, 1, 2 } },
	{ "race_type_spinner", _option_long, VARIANT_FIELD(game_engine_variant.race.race_type), 0, 3, { 0, 1, 2 } },
	{ "laps_to_win_spinner", _option_long, VARIANT_FIELD(universal_variant.score_to_win), 0, 6,
		{ 1, 3, 5, 10, 15, 25 } },
	/* slayer (the PC's rows' names and labels are crossed: kill_penalty's
	row is labelled KILL IN ORDER, kill_in_order's KILL PENALTY; each sets
	what its label says) */
	{ "death_bonus_spinner", _option_byte, VARIANT_FIELD(game_engine_variant.slayer.no_death_bonus), 0, 2, { 0, 1 } },
	{ "kill_penalty_spinner", _option_byte, VARIANT_FIELD(game_engine_variant.slayer.kill_in_order), 0, 2, { 1, 0 } },
	{ "kill_in_order_spinner", _option_byte, VARIANT_FIELD(game_engine_variant.slayer.no_kill_penalty), 0, 2,
		{ 0, 1 } },
	/* (up to 500, for big games: tools/port_settings.py's STRING_INSERTS) */
	{ "kills_to_win_spinner", _option_long, VARIANT_FIELD(universal_variant.score_to_win), 0, 11,
		{ 5, 10, 15, 25, 50, 75, 100, 150, 200, 250, 500 } },
	/* team options */
	{ "friendly_fire_spinner", _option_short, OPTIONS_FIELD(friendly_fire), 0, 4,
		{ _friendly_fire_off, _friendly_fire_on, _friendly_fire_shields_only, _friendly_fire_explosives_only } },
	{ "friendly_fire_penalty_spinner", _option_short, OPTIONS_FIELD(friendly_fire_penalty), 0, 4, { 0, 5, 10, 15 } },
	{ "autobalance_spinner", _option_option_byte, OPTIONS_FIELD(auto_team_balance), 0, 2, { 0, 1 } },
	/* vehicle options (the side's set and counts: vehicles_update) */
	{ "vehicles_respawn_spinner", _option_short, OPTIONS_FIELD(vehicle_respawn_time), 0, 7,
		{ 0, 30, 60, 90, 120, 180, 300 } },
};

/* (an instance's name is its definition's cut to 31 characters:
"item_options_infinite_grenades_") */
#define WIDGET_NAME_LENGTH 31

static struct gametype_option const *gametype_option_named(char const *spinner)
{
	short index;

	for (index = 0; index < NUMBEROF(gametype_options); index++)
	{
		if (!strncmp(gametype_options[index].spinner, spinner, WIDGET_NAME_LENGTH))
			return &gametype_options[index];
	}
	return NULL;
}

static long gametype_option_value(struct gametype_option const *option, struct game_variant *variant,
	struct game_variant_options *options)
{
	byte *v = (byte *)variant;
	byte *o = (byte *)options;

	switch (option->kind)
	{
	case _option_long: return *(long *)(v + option->offset);
	case _option_byte: return v[option->offset] != 0;
	case _option_flag: return (variant->universal_variant.flags & option->argument) != 0;
	case _option_health: return (long)(variant->universal_variant.health * 10.0f + 0.5f);
	case _option_short: return *(short *)(o + option->offset);
	case _option_option_byte: return o[option->offset];
	case _option_radar: return options->radar_players;
	case _option_spawn:
		return options->loadout == _loadout_custom ? 2 :
			(variant->universal_variant.flags & FLAG(_game_variant_generic_starting_equipment_bit)) != 0;
	}
	return 0;
}

static void gametype_option_value_set(struct gametype_option const *option, long value, struct game_variant *variant,
	struct game_variant_options *options)
{
	byte *v = (byte *)variant;
	byte *o = (byte *)options;

	switch (option->kind)
	{
	case _option_long: *(long *)(v + option->offset) = value; break;
	case _option_byte: v[option->offset] = (byte)value; break;
	case _option_flag:
		if (value)
			variant->universal_variant.flags |= option->argument;
		else
			variant->universal_variant.flags &= ~option->argument;
		break;
	case _option_health: variant->universal_variant.health = (real)value / 10.0f; break;
	case _option_short: *(short *)(o + option->offset) = (short)value; break;
	case _option_option_byte: o[option->offset] = (byte)value; break;
	case _option_spawn:
		/* (a custom loadout leaves the generic-equipment flag as it was) */
		options->loadout = value == 2 ? _loadout_custom : _loadout_category;
		if (value == 1)
			variant->universal_variant.flags |= FLAG(_game_variant_generic_starting_equipment_bit);
		else if (value == 0)
			variant->universal_variant.flags &= ~FLAG(_game_variant_generic_starting_equipment_bit);
		break;
	case _option_radar:
		/* (and the Xbox's flag: other players on the tracker or not) */
		options->radar_players = (byte)value;
		if (value == _radar_players_none)
			variant->universal_variant.flags &= ~FLAG(_game_variant_draw_object_in_motion_sensor_bit);
		else
			variant->universal_variant.flags |= FLAG(_game_variant_draw_object_in_motion_sensor_bit);
		break;
	}
}

/* the value's place in the option's list: its own, else the nearest */
static short gametype_option_index(struct gametype_option const *option, long value)
{
	short index, best = 0;
	long best_distance = 0x7FFFFFFF;

	for (index = 0; index < option->count; index++)
	{
		long distance = option->values[index] > value ? option->values[index] - value : value - option->values[index];

		if (distance < best_distance)
		{
			best_distance = distance;
			best = index;
		}
	}
	return best;
}

/* a row's spinners from the gametype (or the gametype from them, if save) */
static void gametype_option_row(struct widget_instance *row, boolean save)
{
	struct game_variant *variant = edit_variant();
	struct game_variant_options *options = edit_options();
	struct widget_instance *spinner;

	if (!variant || !options)
		return;
	for (spinner = row->child; spinner; spinner = spinner->next)
	{
		/* (a spinner: its label's name, cut to 31 characters, can be
		the same as its own) */
		struct gametype_option const *option = spinner->type == 2 ? gametype_option_named(spinner->name) : NULL;

		if (!option)
			continue;
		if (save)
		{
			short index = (short)PIN(spinner->parameters.list.selected_index, 0, option->count - 1);

			gametype_option_value_set(option, option->values[index], variant, options);
		}
		else
			spinner->parameters.list.selected_index =
				gametype_option_index(option, gametype_option_value(option, variant, options));
	}
}

/* each of the screen's option rows' spinner, with the option */
static void gametype_options_each(struct widget_instance *list, boolean save)
{
	struct widget_instance *row;
	boolean game_screen = named(list, "op_teams_hud", 0) != NULL;

	for (row = list->child; row; row = row->next)
	{
		/* the GAME screen carries every type's rows; only the shown ones are saved */
		if (save && game_screen && !row->visible)
			continue;
		gametype_option_row(row, save);
	}
}

/* the GAME screen of the gametype editor holds the rows of every type (the
score to win in each one's unit, team play, the type's own options): the current
type's are shown, packed to the first row's place */
static void game_options_show(struct widget_instance *list)
{
	static char const *const order[] =
	{
		"op_captures_to_win", "op_koth_score_to_win", "op_score_to_win", "op_laps_to_win",
		"op_kills_to_win", "op_time_limit", "op_team_play", "op_koth_team_play", "op_teams_hud",
		"op_type_ctf", "op_type_slayer", "op_type_oddball", "op_type_koth", "op_type_race",
	};
	/* by engine (1 CTF, 2 Slayer, 3 Oddball, 4 King, 5 Race): the score row, team play row, type row */
	static char const *const score[] = { NULL, "op_captures_to_win", "op_kills_to_win", "op_score_to_win",
		"op_koth_score_to_win", "op_laps_to_win" };
	static char const *const teams[] = { NULL, NULL, "op_team_play", "op_team_play", "op_koth_team_play",
		"op_team_play" };
	static char const *const type[] = { NULL, "op_type_ctf", "op_type_slayer", "op_type_oddball",
		"op_type_koth", "op_type_race" };
	struct widget_instance *first = named(list, order[0], 0);
	struct widget_instance *second = named(list, "op_time_limit", 0);
	long engine = PIN(edit_variant()->game_engine_index, 1, 5);
	short slot = 0, row, pitch;

	if (!first || !second || second->vertical_offset <= first->vertical_offset)
		return;
	pitch = second->vertical_offset - first->vertical_offset;
	for (row = 0; row < NUMBEROF(order); row++)
	{
		struct widget_instance *widget = named(list, order[row], 0);
		boolean wanted = FALSE;

		if (!widget)
			continue;
		if (row < 5)
			wanted = !strcmp(order[row], score[engine]);
		else if (!strncmp(order[row], "op_type_", 8))
			wanted = !strcmp(order[row], type[engine]);
		else if (!strcmp(order[row], "op_team_play") || !strcmp(order[row], "op_koth_team_play"))
			wanted = teams[engine] && !strcmp(order[row], teams[engine]);
		else
			wanted = TRUE;
		widget->visible = wanted;
		if (wanted)
			widget->vertical_offset = first->vertical_offset + slot++ * pitch;
	}
}

/* the options' list of a button of its bar (OK's): the one above it whose
rows are its options */
static struct widget_instance *gametype_options_list(struct widget_instance *widget)
{
	struct widget_instance *list;

	for (list = widget; list; list = list->parent)
	{
		struct widget_instance *child;

		for (child = list->child; child; child = child->next)
		{
			if (!strncmp(child->name, "op_", 3))
				return list;
		}
	}
	return NULL;
}

/* ---- the vehicle options: a side's (red's, blue's) set and counts, on
the spinners while its side is shown */

static char const *const vehicle_spinners[NUMBER_OF_VARIANT_VEHICLES] =
{
	"warthog_spinner", "ghost_spinner", "scorpion_spinner", "rwarthog_spinner", "banshee_spinner", "cgturret_spinner"
};
/* (the presets' spinner: the vehicle sets 0 to 7, then PC and CUSTOM) */
#define VEHICLE_PRESET_PC 8
#define VEHICLE_PRESET_CUSTOM 9

static struct widget_instance *vehicle_spinner(struct widget_instance *list, char const *name)
{
	struct widget_instance *row;

	for (row = list->child; row; row = row->next)
	{
		struct widget_instance *spinner = named(row, name, 0);

		if (spinner)
			return spinner;
	}
	return NULL;
}

/* the presets' spinner index of the side's stored set */
static short vehicles_preset_index(struct game_variant_options const *options, short side)
{
	return options->vehicle_set[side] == VARIANT_VEHICLE_SET_CUSTOM ?
		VEHICLE_PRESET_CUSTOM : options->vehicle_set[side] == VARIANT_VEHICLE_SET_PC ?
		VEHICLE_PRESET_PC : (short)MIN(options->vehicle_set[side], VEHICLE_PRESET_PC - 1);
}

/* the preset the screen's spinner last showed (the VEHICLE TYPES screen makes the set CUSTOM behind it) */
static short vehicle_preset_seen = NONE;

static void vehicles_show(struct widget_instance *list)
{
	struct game_variant_options *options = edit_options();
	struct widget_instance *spinner;
	short side = gametype_edit.vehicle_side, index;

	if (!options)
		return;
	if ((spinner = vehicle_spinner(list, "team_spinner")) != NULL)
		spinner->parameters.list.selected_index = side;
	if ((spinner = vehicle_spinner(list, "vehicle_presets_spinner")) != NULL)
		spinner->parameters.list.selected_index = vehicles_preset_index(options, side);
	for (index = 0; index < NUMBER_OF_VARIANT_VEHICLES; index++)
	{
		if ((spinner = vehicle_spinner(list, vehicle_spinners[index])) != NULL)
			spinner->parameters.list.selected_index =
				(short)MIN(options->vehicle_counts[side][index], MAXIMUM_VARIANT_VEHICLE_COUNT);
	}
	vehicle_preset_seen = vehicles_preset_index(options, side);
}

/* the side shown's spinners kept (and the Xbox's vehicle set: red's, if it
is one of the Xbox's) */
static void vehicles_keep(struct widget_instance *list)
{
	struct game_variant *variant = edit_variant();
	struct game_variant_options *options = edit_options();
	struct widget_instance *spinner;
	short side = gametype_edit.vehicle_side, index;

	if (!options || !variant)
		return;
	if ((spinner = vehicle_spinner(list, "vehicle_presets_spinner")) != NULL)
		options->vehicle_set[side] = spinner->parameters.list.selected_index >= VEHICLE_PRESET_CUSTOM ?
			VARIANT_VEHICLE_SET_CUSTOM : spinner->parameters.list.selected_index == VEHICLE_PRESET_PC ?
			VARIANT_VEHICLE_SET_PC : (byte)spinner->parameters.list.selected_index;
	for (index = 0; index < NUMBER_OF_VARIANT_VEHICLES; index++)
	{
		if ((spinner = vehicle_spinner(list, vehicle_spinners[index])) != NULL)
			options->vehicle_counts[side][index] =
				(byte)PIN(spinner->parameters.list.selected_index, 0, MAXIMUM_VARIANT_VEHICLE_COUNT);
	}
	variant->universal_variant.vehicle_set = options->vehicle_set[0] <= 4 ? options->vehicle_set[0] : 0;
}

/* the screen's respawn time kept as it changes, as its set and counts are
(only a move off the stored value's place: a stored time between the
spinner's values stays until the spinner is moved) */
static void vehicles_respawn_keep(struct widget_instance *list)
{
	struct game_variant *variant = edit_variant();
	struct game_variant_options *options = edit_options();
	struct gametype_option const *option = gametype_option_named("vehicles_respawn_spinner");
	struct widget_instance *row, *spinner;

	if (!variant || !options || !option)
		return;
	for (row = list->child; row; row = row->next)
	{
		for (spinner = row->child; spinner; spinner = spinner->next)
		{
			short index;

			if (spinner->type != 2 || gametype_option_named(spinner->name) != option)
				continue;
			index = (short)PIN(spinner->parameters.list.selected_index, 0, option->count - 1);
			if (index != gametype_option_index(option, gametype_option_value(option, variant, options)))
				gametype_option_value_set(option, option->values[index], variant, options);
			return;
		}
	}
}

/* "mp prof vehicles update": the side changed (the one left kept, the other
shown); a count changed makes the side's set CUSTOM. port: every change is
kept as it is made, set included, as the counts always were: the screen's
B leaves without its OK (the respawn time too: vehicles_respawn_keep), and a set left behind its counts (the gametype's
own, e.g. Slayer Pro's none) placed no vehicle in the game's first round */
static void vehicles_update(struct widget_instance *list)
{
	struct game_variant_options *options = edit_options();
	struct widget_instance *team = vehicle_spinner(list, "team_spinner");
	struct widget_instance *preset = vehicle_spinner(list, "vehicle_presets_spinner");
	boolean changed = FALSE;
	short index;

	if (!options)
		return;
	vehicles_respawn_keep(list);
	if (team && team->parameters.list.selected_index != gametype_edit.vehicle_side)
	{
		vehicles_keep(list);
		gametype_edit.vehicle_side = (short)PIN(team->parameters.list.selected_index, 0, 1);
		vehicles_show(list);
		return;
	}
	if (!preset && !team)
	{
		/* (the VEHICLE TYPES screen: its counts, and the side's set is CUSTOM once one changes) */
		for (index = 0; index < NUMBER_OF_VARIANT_VEHICLES; index++)
		{
			struct widget_instance *spinner = vehicle_spinner(list, vehicle_spinners[index]);

			if (spinner && spinner->parameters.list.selected_index !=
				options->vehicle_counts[gametype_edit.vehicle_side][index])
			{
				options->vehicle_set[gametype_edit.vehicle_side] = VARIANT_VEHICLE_SET_CUSTOM;
				changed = TRUE;
			}
		}
		if (changed)
			vehicles_keep(list);
		return;
	}
	/* (back from VEHICLE TYPES: the preset it changed is shown, not overwritten) */
	if (preset && preset->parameters.list.selected_index == vehicle_preset_seen &&
		vehicles_preset_index(options, gametype_edit.vehicle_side) != vehicle_preset_seen)
	{
		preset->parameters.list.selected_index = vehicles_preset_index(options, gametype_edit.vehicle_side);
		vehicle_preset_seen = preset->parameters.list.selected_index;
		return;
	}
	for (index = 0; preset && index < NUMBER_OF_VARIANT_VEHICLES; index++)
	{
		struct widget_instance *spinner = vehicle_spinner(list, vehicle_spinners[index]);

		if (spinner && spinner->parameters.list.selected_index !=
			options->vehicle_counts[gametype_edit.vehicle_side][index])
		{
			options->vehicle_counts[gametype_edit.vehicle_side][index] = (byte)spinner->parameters.list.selected_index;
			preset->parameters.list.selected_index = VEHICLE_PRESET_CUSTOM;
			changed = TRUE;
		}
	}
	if (changed || (preset && preset->parameters.list.selected_index !=
		vehicles_preset_index(options, gametype_edit.vehicle_side)))
	{
		vehicles_keep(list);
		if (preset)
			vehicle_preset_seen = preset->parameters.list.selected_index;
	}
}

/* "mp profile init X" (the list's creation): its spinners from the gametype */
static boolean gametype_options_init(struct widget_instance *list)
{
	if (!edit_variant())
		return campaign_fail();
	gametype_options_each(list, FALSE);
	if (named(list, "op_teams_hud", 0))
		game_options_show(list);
	if (named(list, "op_team", 0) || named(list, "op_warthog", 0))
		vehicles_show(list);
	return TRUE;
}

/* "mp profile set X" (OK): the gametype from its spinners */
static boolean gametype_options_save(struct widget_instance *widget)
{
	struct widget_instance *list = gametype_options_list(widget);

	if (!list || !edit_variant())
		return campaign_fail();
	if (named(list, "op_team", 0))
		vehicles_keep(list);
	gametype_options_each(list, TRUE);
	return TRUE;
}

/* ---- Server Setup's options: a copy of the game's gametype (the one chosen
before), edited by the editor's screens, the game's on START GAME */

static void gametype_setup_begin(void)
{
	if (gametype_edit.setup)
		return;
	if (!player_ui_game_variant_specified(&gametype_edit.setup_variant))
		return;
	gametype_edit.setup_options = *player_ui_get_game_variant_options();
	gametype_edit.setup = TRUE;
	gametype_edit.vehicle_side = 0;
}

static void gametype_setup_end(void)
{
	gametype_edit.setup = FALSE;
}

static boolean gametype_setup_apply(void)
{
	boolean applied = !gametype_edit.setup ||
		ui_widget_port_game_variant_set(&gametype_edit.setup_variant, &gametype_edit.setup_options);

	gametype_edit.setup = FALSE;
	return applied;
}

/* the game type row's: the gametype's name and type */
static void gametype_setup_type(wchar_t *text)
{
	wchar_t name[NUMBEROF(gametype_edit.setup_variant.human_readable_game_description) + 1];

	text[0] = 0;
	if (!gametype_edit.setup)
		return;
	ustrncpy(name, gametype_edit.setup_variant.human_readable_game_description, NUMBEROF(name) - 1);
	name[NUMBEROF(name) - 1] = 0;
	usnprintf(text, ROW_TEXT_LENGTH - 1, L"%s (%s%s)", name,
		engine_names[PIN(gametype_edit.setup_variant.game_engine_index, 0, 5)],
		gametype_edit.setup_variant.universal_variant.teams ? L", TEAMS" : L"");
	text[ROW_TEXT_LENGTH - 1] = 0;
}

/* "port setup edit" (a Server Setup option's row): its screen edits the copy */
static boolean gametype_setup_edit(void)
{
	gametype_setup_begin();
	return gametype_edit.setup || campaign_fail();
}

/* ---- Edit Gametypes' list */

static void gametype_edit_read(void)
{
	short last;

	gametype_edit.count = ui_widget_port_gametypes(gametype_edit.gametypes, MAXIMUM_GAMETYPES, &last);
	gametype_edit.chosen = (short)MIN(gametype_edit.chosen, MAX(0, gametype_edit.count - 1));
	gametype_edit.stale = FALSE;
}

/* the number of rows a list has (its children named list_item_N), at most
maximum: a screen's rows are as many as its layout fits */
static short list_rows(struct widget_instance *list, short maximum)
{
	struct widget_instance *child;
	short rows = 0;

	for (child = list->child; child && rows < maximum; child = child->next)
	{
		if (!ui_widget_port_list_row(child))
			break;
		rows++;
	}
	return (short)MAX(1, rows);
}

/* a gametype's description, as the Xbox's cards show it: a standard
gametype's own (ui\shell\strings\game_variant_descriptions, from the tenth,
by its number), a custom one's by its type and whether it has teams */
static void gametype_card_text(struct widget_instance *text_box, struct game_variant const *variant)
{
	long tag_index = tag_loaded('ustr', "ui\\shell\\strings\\game_variant_descriptions");
	wchar_t const *string;
	short index;

	if (!text_box || tag_index == NONE)
		return;
	if (variant->flags & 1)
		index = (short)((variant->flags >> 8) + 10);
	else
	{
		/* (none and the types after race: the first) */
		short engine = (short)PIN(variant->game_engine_index, 1, 5);

		index = (short)((engine - 1) * 2 + (variant->universal_variant.teams ? 1 : 0));
	}
	string = unicode_string_list_get_string(tag_index, index);
	text_set_length(text_box, string ? string : L"", 256);
}

/* "mp profiles list initialize" (Edit Gametypes'): on the gametype used last */
static boolean gametype_edit_list_initialize(struct widget_instance *list)
{
	short last;
	short rows = list_rows(list, GAMETYPE_EDIT_ROWS);

	gametype_edit.setup = FALSE;
	gametype_edit.count = ui_widget_port_gametypes(gametype_edit.gametypes, MAXIMUM_GAMETYPES, &last);
	gametype_edit.chosen = last;
	gametype_edit.first = (short)MAX(0, MIN(last - rows / 2, gametype_edit.count - rows));
	gametype_edit.stale = FALSE;
	focus_row(list, (short)(gametype_edit.chosen - gametype_edit.first));
	return TRUE;
}

static void gametype_edit_row_text(short row, wchar_t *text)
{
	gametype_display_name(gametype_edit.gametypes[gametype_edit.first + row], text);
}

/* "gt edit list update": the rows (scrolled), the gametype chosen's
picture, name and rules */
static void gametype_edit_list_update(struct widget_instance *list)
{
	struct widget_instance *description = list->parameters.list.extended_description;
	struct widget_instance *widget;
	short focused;
	short rows = list_rows(list, GAMETYPE_EDIT_ROWS);

	if (gametype_edit.stale)
		gametype_edit_read();
	focused = list_scroll(list, &gametype_edit.first, gametype_edit.count, rows);
	if (focused != NONE)
		gametype_edit.chosen = (short)MIN(focused, gametype_edit.count - 1);
	rows_update(list, (short)MIN(gametype_edit.count, rows), gametype_edit_row_text);
	/* (the Xbox look's arrows, while gametypes are above or below the rows) */
	if ((widget = named(list, "scroll_up_arrow", 0)) != NULL)
		widget->visible = gametype_edit.first > 0;
	if ((widget = named(list, "scroll_down_arrow", 0)) != NULL)
		widget->visible = gametype_edit.first + rows < gametype_edit.count;
	/* (the Xbox look's short line that joins the first row's tab to the panel's border) */
	if ((widget = named(list, "first_row_seam", 0)) != NULL)
		widget->visible = focused_row(list) == 0;
	visible_set(named(description, "gametype_right_item", 0), gametype_edit.count > 0);
	/* (DELETE is a custom game type's alone: the bar drops it for a built-in one and for an empty list, and the
	   right-click and press-and-hold popup follows the bar) */
	ui_widget_port_bar_hide(screen_of(list), _gamepad_analog_button_x,
		gametype_edit.chosen >= gametype_edit.count ||
			((unsigned long)gametype_edit.gametypes[gametype_edit.chosen] & PLAYLIST_READ_ONLY_BIT) != 0);
	if (gametype_edit.chosen < gametype_edit.count)
	{
		long profile_index = gametype_edit.gametypes[gametype_edit.chosen];
		struct game_variant variant;
		wchar_t text[ROW_TEXT_LENGTH * 2];

		visible_set(named(description, "locked_gametype_icon", 0),
			((unsigned long)profile_index & PLAYLIST_READ_ONLY_BIT) != 0);
		gametype_display_name(profile_index, text);
		text_set(named(description, "gametype_right_name", 0), text);
		if (playlist_profile_get(profile_index, &variant))
		{
			long engine = PIN(variant.game_engine_index, 0, 5);

			if ((widget = named(description, "gametype_right_pic", 0)) != NULL)
				widget->animation.current_frame_index = menu_gametype_picture_frame(engine);
			if (named(list, "scroll_up_arrow", 0))
				gametype_card_text(named(description, "gametype_right_data", 0), &variant);
			else
			{
				usnprintf(text, NUMBEROF(text) - 1, L"%s\r\n%s\r\nScore to win: %ld", engine_names[engine],
					variant.universal_variant.teams ? L"Teams" : L"Free for all",
					variant.universal_variant.score_to_win);
				text[NUMBEROF(text) - 1] = 0;
				text_set(named(description, "gametype_right_data", 0), text);
			}
		}
	}
	profile_name_show(description);
}

/* "mp profile begin editing" (the list's custom activation: OK, a row's A) */
static boolean gametype_edit_begin(void)
{
	if (gametype_edit.chosen >= gametype_edit.count)
		return campaign_fail();
	gametype_edit.setup = FALSE;
	gametype_edit.vehicle_side = 0;
	return ui_widget_port_gametype_edit_begin(gametype_edit.gametypes[gametype_edit.chosen]);
}

/* begins editing the first gametype (debug.menu_open on an editor of the
Xbox's, which edit what player_ui has begun editing); FALSE if there is none */
boolean pc_menu_gametype_edit_begin(void)
{
	long gametypes[MAXIMUM_GAMETYPES];
	short last;

	if (ui_widget_port_gametypes(gametypes, MAXIMUM_GAMETYPES, &last) < 1)
		return FALSE;
	return ui_widget_port_gametype_edit_begin(gametypes[0]);
}

/* "request del playlist profile" (X, DELETE): not a built-in one */
static boolean gametype_delete_request(void)
{
	long profile_index = gametype_edit.chosen < gametype_edit.count ? gametype_edit.gametypes[gametype_edit.chosen] :
		NONE;

	if (profile_index == NONE || ((unsigned long)profile_index & PLAYLIST_READ_ONLY_BIT))
		return campaign_fail();
	gametype_edit.deleting = profile_index;
	return TRUE;
}

/* "final del playlist profile" */
static boolean gametype_delete_final(void)
{
	boolean deleted = gametype_edit.deleting != NONE && ui_widget_port_gametype_delete(gametype_edit.deleting);

	gametype_edit.deleting = NONE;
	gametype_edit.stale = TRUE;
	return deleted;
}

/* ---- the gametype's screen and the gametype type's */

/* "get edit game settings name": the gametype's name */
static void gametype_edit_name(struct widget_instance *text_box)
{
	struct game_variant *variant = edit_variant();
	wchar_t name[NUMBEROF(variant->human_readable_game_description) + 1];

	if (!variant)
		return;
	ustrncpy(name, variant->human_readable_game_description, NUMBEROF(name) - 1);
	name[NUMBEROF(name) - 1] = 0;
	text_set(text_box, name);
}

/* "game settings lists text update": the help of the option with the
focus, for its value (the description's strings are each option's values'
helps in turn), as the Xbox's, which stops the game on the buttons' row */
boolean ui_patched_options_help_update(struct widget_instance *list);

static void gametype_option_help(struct widget_instance *list)
{
	struct widget_instance *description = list->parameters.list.extended_description;
	struct widget_instance *row;
	short index = 0;

	/* (Item Options: the weapon set's row for a category loadout, the two
	weapons' for a custom one) */
	if (named(list, "spawn_weapons_spinner", 0))
	{
		boolean custom = named(list, "spawn_weapons_spinner", 0)->parameters.list.selected_index == 2;

		visible_set(named(list, "op_choose_weapons", 0), custom);
	}
	/* (a list a patch changed numbers its rows' helps itself: ui_widget_game_data_input_functions.c) */
	if (ui_patched_options_help_update(list))
		return;
	/* (the server browser's filters, hidden: their helps are fewer than
	their values) */
	if (!description || !list->focused_child || !strncmp(list->name, "filters", 7))
		return;
	for (row = list->child; row; row = row->next)
	{
		struct widget_instance *spinner;

		for (spinner = row->child; spinner && spinner->type != 2 /* spinner */; spinner = spinner->next)
			;
		if (row == list->focused_child)
		{
			if (spinner)
				description->parameters.text_box.string_list_index = (short)(index + spinner->parameters.list.selected_index);
			return;
		}
		if (spinner)
			index += spinner->parameters.list.number_of_items;
	}
}

static char const *const engine_items[] =
{
	/* (the type list's rows, in order: game_engine_ctf and so on) */
	"gametype_select_ctf_item", "gametype_select_koth_item", "gametype_select_slayer_item",
	"gametype_select_oddball_item", "gametype_select_race_item"
};
static long const engine_of_item[] = { 1, 4, 2, 3, 5 };

/* "mp profile init game engine": the gametype's type focused */
static boolean gametype_engine_init(struct widget_instance *list)
{
	struct game_variant *variant = edit_variant();
	short index;

	if (!variant)
		return campaign_fail();
	for (index = 0; index < NUMBEROF(engine_items); index++)
	{
		if (engine_of_item[index] == variant->game_engine_index)
			focus_row(list, index);
	}
	return TRUE;
}

/* "mp profile set game engine" (a type's A): another type clears the type's
own rules (as the Xbox's) */
static boolean gametype_engine_set(struct widget_instance *item)
{
	struct game_variant *variant = edit_variant();
	short index;

	if (!variant)
		return campaign_fail();
	for (index = 0; index < NUMBEROF(engine_items); index++)
	{
		if (!strcmp(item->name, engine_items[index]))
		{
			if (variant->game_engine_index != engine_of_item[index])
				csmemset(&variant->game_engine_variant, 0, sizeof(variant->game_engine_variant));
			variant->game_engine_index = engine_of_item[index];
			return TRUE;
		}
	}
	return campaign_fail();
}

/* "mp edit profile set rule text": the gametype's type (its string in
ui\multiplayer_game_text, as the Xbox's: capture the flag 3, slayer 4,
oddball 5, king of the hill 6, race 7, unknown 8) */
static void gametype_engine_name(struct widget_instance *text_box)
{
	static short const strings[] = { 8, 3, 4, 5, 6, 7 };
	struct game_variant *variant = edit_variant();

	if (variant)
		text_box->parameters.text_box.string_list_index = strings[PIN(variant->game_engine_index, 0, 5)];
}

/* "port respawn state": the PLAYER screen's RESPAWN row's state word, the respawn time (the rest of RESPAWN
OPTIONS is behind the row) */
static void respawn_state_show(struct widget_instance *text_box)
{
	struct game_variant *variant = edit_variant();
	wchar_t text[16];
	char word[16];
	long seconds;

	if (!variant)
		return;
	seconds = variant->universal_variant.respawn_time / 30;
	if (seconds <= 0)
		snprintf(word, sizeof(word), "INSTANT");
	else
		snprintf(word, sizeof(word), "%ld SEC", seconds);
	halo_menus_utf16(word, (unsigned short *)text, NUMBEROF(text));
	text_set_length(text_box, text, NUMBEROF(text));
}

/* "port setting state": a text of a setting (tools/port_settings.py's rows that open a screen of their own, like
NETWORK's MAPS) shows the string of the setting's value, as a spinner of it would */
static void setting_state_show(struct widget_instance *text_box)
{
	struct pc_menu_setting *setting = pc_menu_setting_get(text_box->definition_tag_index);
	char current[300];

	if (setting && setting_text(setting->setting, current, sizeof(current), FALSE))
		text_box->parameters.text_box.string_list_index = setting_value_index(setting, current);
}

/* "port teams hud state": the GAME screen's TEAMS & HUD row's state word, the friendly-fire rule */
static void teams_hud_state_show(struct widget_instance *text_box)
{
	struct game_variant_options *options = edit_options();
	static char const *const words[] = { "OFF", "ON", "SHIELDS", "EXPLOSIVES" };
	wchar_t text[16];
	short index;

	if (!options)
		return;
	index = options->friendly_fire == _friendly_fire_on ? 1 : options->friendly_fire == _friendly_fire_shields_only ? 2 :
		options->friendly_fire == _friendly_fire_explosives_only ? 3 : 0;
	halo_menus_utf16((char *)words[index], (unsigned short *)text, NUMBEROF(text));
	text_set_length(text_box, text, NUMBEROF(text));
}

/* ---------- public code */

boolean pc_menu_event_function_invoke(
	struct widget_instance *widget,
	struct event_record *event,
	long function_index,
	boolean *widget_deleted)
{
	short controller = event_controller(widget, event);

	switch (function_index)
	{
	case _pc_menu_function_quit_game:
		platform_request_quit();
		return TRUE;
	case _pc_menu_function_setting_load:
		return setting_load(widget);
	case _pc_menu_function_setting_save:
		return setting_save(widget);
	}
	{
		char const *name = pc_menu_function_name(function_index);

		if (!name)
			return FALSE;
		if (!strcmp(name, "main menu quit game"))
		{
			platform_request_quit();
		}
		else if (!strcmp(name, "profile set edit begin"))
		{
			return profile_edit_begin(widget, event, widget_deleted);
		}
		else if (!strcmp(name, "new campaign decision"))
		{
			return new_profile_decision(widget, event, widget_deleted);
		}
		/* (the press posted is the controller's that chose the button: a
		split screen player's LEAVE is theirs) */
		else if (!strcmp(name, "mouse emit accept event"))
		{
			event_manager_post_button(controller, BUTTON_A);
		}
		else if (!strcmp(name, "mouse emit back event"))
		{
			event_manager_post_button(controller, BUTTON_B);
		}
		else if (!strcmp(name, "mouse emit x event"))
		{
			event_manager_post_button(controller, BUTTON_X);
		}
		else if (!strcmp(name, "emit custom activation event"))
		{
			struct widget_instance *top = widget;

			while (top->parent)
				top = top->parent;
			boolean deleted;

			ui_widget_port_dispatch_event(top, EVENT_CUSTOM_ACTIVATION, event_controller(widget, event), &deleted);
			if (deleted)
				*widget_deleted = TRUE;
		}
		else if (!strcmp(name, "port map grid left"))
			return map_grid_direction(widget, -1, 0);
		else if (!strcmp(name, "port map grid right"))
			return map_grid_direction(widget, 1, 0);
		else if (!strcmp(name, "port map grid up"))
			return map_grid_direction(widget, 0, -1);
		else if (!strcmp(name, "port map grid down"))
			return map_grid_direction(widget, 0, 1);
		else if (!strcmp(name, "mp type set mode"))
		{
			if (menu_row_disabled(widget))
				return campaign_fail();
			lan_mode = strstr(widget->name, "_lan_") != NULL;
			multiplayer_mode_set(widget);
			/* (Create's: the map list only for a game made, "join controller
			to mp game" before; it fails with the game's port in use, by
			another copy of the game) */
			if ((multiplayer.mode == _multiplayer_mode_host_internet ||
				multiplayer.mode == _multiplayer_mode_host_lan) && !global_network_game_server_get())
			{
				platform_log("menus: the game could not be made (is its port in use?)");
				return campaign_fail();
			}
		}
		else if (!strcmp(name, "gamespy screen init"))
		{
			return browser_initialize(widget, event, widget_deleted);
		}
		else if (!strcmp(name, "port chip select"))
			return chip_select(widget);
		else if (!strcmp(name, "port chip row leave"))
		{
			chip_row_leave(chip_row_holding(widget));
			return TRUE;
		}
		else if (!strcmp(name, "port chip row up"))
		{
			chip_row_up(chip_row_holding(widget));
			return TRUE;
		}
		else if (!strcmp(name, "port chip row back"))
		{
			/* (B on a chip row whose screen's B is its content's, as the Map screen's list's: the content's) */
			struct widget_instance *row = chip_row_holding(widget);
			struct widget_instance *content = row ? widget_with_tag(screen_of(row), meta_of(row)->chip_row) : NULL;
			boolean deleted = FALSE;

			if (content)
				ui_widget_port_dispatch_event(content, BUTTON_B, event_controller(widget, event), &deleted);
			if (deleted)
				*widget_deleted = TRUE;
			return TRUE;
		}
		else if (!strncmp(name, LIST_DETAIL_EVENT, sizeof(LIST_DETAIL_EVENT) - 1))
			return list_detail_event(widget, name + sizeof(LIST_DETAIL_EVENT) - 1, controller, widget_deleted);
		else if (!strcmp(name, "port browser filters reset"))
			return browser_filters_reset(widget);
		else if (!strcmp(name, "port browser filters open"))
			return browser_filters_open(widget, widget_deleted);
		else if (!strcmp(name, "port browser ip open"))
		{
			return ui_widget_port_open(widget, DIRECT_IP_NAME, widget_deleted) || campaign_fail();
		}
		else if (!strcmp(name, "port browser join big confirm"))
		{
			return browser_join_big_finish(widget, widget_deleted, TRUE);
		}
		else if (!strcmp(name, "port browser join big back"))
		{
			return browser_join_big_finish(widget, widget_deleted, FALSE);
		}
		else if (!strcmp(name, "gamespy back handler") && text_field_editing(NULL))
		{
			text_field_end(FALSE);
		}
		else if (!strcmp(name, "port setup edit"))
		{
			return gametype_setup_edit();
		}
		else if (!strcmp(name, "mp profile save changes"))
		{
			if (gametype_edit.setup)
			{
				/* The setup copy survives returning to Server Setup; START GAME applies it. */
				ui_widget_port_go_back(widget);
				*widget_deleted = TRUE;
				return TRUE;
			}
			return ui_widget_port_gametype_save(widget, widget_deleted);
		}
		else if (!strcmp(name, "close if not editing profile"))
		{
			return gametype_edit.setup || game_function(name, widget, event, widget_deleted);
		}
		else if (!strcmp(name, "mp profile change name"))
		{
			return gametype_edit.setup ? campaign_fail() : game_function(name, widget, event, widget_deleted);
		}
		else if (!strcmp(name, "mp profile end editing"))
		{
			return gametype_edit.setup || game_function(name, widget, event, widget_deleted);
		}
		else if (!strcmp(name, "mp profile begin editing"))
		{
			return gametype_edit_begin();
		}
		else if (!strcmp(name, "request del playlist profile"))
		{
			return gametype_delete_request();
		}
		else if (!strcmp(name, "final del playlist profile"))
		{
			return gametype_delete_final();
		}
		else if (!strcmp(name, "mp profile init game engine"))
		{
			return gametype_engine_init(widget);
		}
		else if (!strcmp(name, "mp profile set game engine"))
		{
			return gametype_engine_set(widget);
		}
		else if (!strncmp(name, "mp profile init ", 16) || !strcmp(name, "mp prof init teamplay options") ||
			!strcmp(name, "mp prof init vehicle options"))
		{
			return gametype_options_init(widget);
		}
		else if ((!strncmp(name, "mp profile set ", 15) && strcmp(name, "mp profile set for game")) ||
			!strcmp(name, "mp prof save teamplay options") || !strcmp(name, "mp prof save vehicle options"))
		{
			return gametype_options_save(widget);
		}
		else if (!strcmp(name, "port lobby preview join"))
		{
			return preview_join(widget, controller, widget_deleted);
		}
		else if (!strcmp(name, "gamespy screen dispose"))
		{
			lobby_browser_end();
		}
		else if (!strcmp(name, "port pause end game"))
		{
			return pause_end_game();
		}
		else if (!strcmp(name, "player profile save changes"))
		{
			return profile_save_changes(widget, widget_deleted);
		}
		else if (!strcmp(name, "direct ip connect init"))
			return direct_ip_initialize(widget);
		else if (!strcmp(name, "direct ip edit field"))
			return direct_ip_edit(widget);
		else if (!strcmp(name, "direct ip connect go"))
		{
			return direct_ip_connect(widget, event, controller, widget_deleted);
		}
		else if (!strcmp(name, "port browser create"))
		{
			return browser_create(widget, event, controller, widget_deleted);
		}
		else if (!strcmp(name, "join controller to mp game"))
		{
			return multiplayer_host(widget, event, controller, widget_deleted);
		}
		else if (!strcmp(name, "mp level list initialize"))
		{
			return map_list_initialize(widget);
		}
		else if (!strcmp(name, "mp level select"))
		{
			return map_list_choose(widget, controller, widget_deleted);
		}
		else if (!strcmp(name, "port map list back"))
		{
			return map_list_back(widget, widget_deleted);
		}
		else if (!strcmp(name, "mp profiles list initialize"))
		{
			if (!strcmp(widget->name, "playlist_select_list"))
				return gametype_edit_list_initialize(widget);
			return gametype_list_initialize(widget);
		}
		else if (!strcmp(name, "mp profile set for game"))
		{
			return gametype_choose();
		}
		else if (!strcmp(name, "server settings init"))
		{
			return server_settings_initialize(widget);
		}
		else if (!strcmp(name, "ss edit server name"))
		{
			return server_name_edit(widget);
		}
		else if (!strcmp(name, "ss edit server password"))
		{
			return server_password_edit(widget);
		}
		else if (!strcmp(name, "port password init"))
		{
			return password_screen_initialize(widget);
		}
		else if (!strcmp(name, "port password edit"))
		{
			return password_screen_edit(widget, widget_deleted);
		}
		else if (!strcmp(name, "port password join"))
		{
			return password_screen_join(widget, widget_deleted);
		}
		else if (!strcmp(name, "port password togglehide"))
		{
			return password_screen_togglehide();
		}
		else if (!strcmp(name, "port password back"))
		{
			return password_screen_back(widget, widget_deleted);
		}
		else if (!strcmp(name, "port code open"))
		{
			return ui_widget_port_open(widget, CODE_NAME, widget_deleted);
		}
		else if (!strcmp(name, "port code init"))
		{
			return code_screen_initialize(widget, event, widget_deleted);
		}
		else if (!strcmp(name, "port code edit"))
		{
			return code_screen_edit(widget, widget_deleted);
		}
		else if (!strcmp(name, "port code join"))
		{
			return code_screen_join(widget, controller, widget_deleted);
		}
		else if (!strcmp(name, "port code back"))
		{
			return code_screen_back(widget, widget_deleted);
		}
		else if (!strcmp(name, "ss copy invite"))
		{
			return invite_copy();
		}
		else if (!strcmp(name, "port lobby share"))
		{
			return lobby_share();
		}
		else if (!strcmp(name, "ss start game"))
		{
			return server_start();
		}
		else if (!strcmp(name, "single prev cl item activated"))
		{
			item_activated(widget, event_controller(widget, event), widget_deleted);
		}
		else if (!strcmp(name, "coop options init"))
		{
			coop_options_init(screen_of(widget));
		}
		else if (!strcmp(name, "port setting changed"))
		{
			struct pc_menu_setting *setting = pc_menu_setting_get(widget->definition_tag_index);

			if (spinner_item(widget))
				return TRUE;
			return setting ? setting_apply_now(widget, setting) : FALSE;
		}
		else if (!strcmp(name, "port settings close"))
		{
			platform_display_apply();
		}
		else if (!strcmp(name, "port settings defaults apply"))
		{
			settings_each(screen_of(widget), setting_default_show);
			settings_each(screen_of(widget), setting_apply_now);
		}
		else if (!strcmp(name, "port controls init"))
		{
			controls_screen.apply_now = TRUE;
			return controls_load(FALSE);
		}
		else if (!strcmp(name, "port controls defaults"))
		{
			return controls_load(TRUE) && controls_save();
		}
		else if (!strcmp(name, "coop options changed"))
		{
			coop_options_save(screen_of(widget));
		}
		else if (!strcmp(name, "controls begin binding"))
		{
			return control_capture_begin(widget);
		}
		else if (!strcmp(name, "port lobby open"))
		{
			return lobby_join_reset();
		}
		else if (!strcmp(name, "port lobby join"))
		{
			return lobby_join_start(controller);
		}
		else if (!strcmp(name, "port lobby scroll up"))
		{
			return lobby_scroll(controller, -1);
		}
		else if (!strcmp(name, "port lobby scroll down"))
		{
			return lobby_scroll(controller, 1);
		}
		else if (!strcmp(name, "port lobby team left"))
		{
			return lobby_team_set(controller, 0);
		}
		else if (!strcmp(name, "port lobby team right"))
		{
			return lobby_team_set(controller, 1);
		}
		else if (!strcmp(name, "port lobby leave"))
		{
			return lobby_leave(widget, event, controller, widget_deleted);
		}
		else if (!strcmp(name, "port lobby player list initialize"))
		{
			return lobby_player_list_initialize(widget);
		}
		else if (!strcmp(name, "port lobby player choose"))
		{
			return lobby_player_choose();
		}
		else if (!strcmp(name, "port lobby preview add"))
		{
			return preview_add(controller);
		}
		else if (!strcmp(name, "port lobby preview leave"))
		{
			return preview_leave(controller);
		}
		else if (!strcmp(name, "controls binding slot"))
		{
			controls_screen.slot = (short)!controls_screen.slot;
		}
		else if (!strcmp(name, "port option row init"))
		{
			/* (an option row of the Xbox look's Item Options, which its own functions do not know) */
			gametype_option_row(widget, FALSE);
		}
		else if (!strcmp(name, "port option row save"))
		{
			gametype_option_row(widget, TRUE);
		}
		else if (!strcmp(name, "port delete finish"))
		{
			return ui_widget_port_delete_finish(widget, widget_deleted);
		}
		else if (!strcmp(name, "port open website") || !strcmp(name, "port open privacy") ||
			!strcmp(name, "port open license"))
		{
#ifdef HALO_IOS
			/* (pages in host_open_website.h: 0 the site, 1 its privacy page, 2 the license) */
			host_sdl_open_website(!strcmp(name, "port open privacy") ? 1 : !strcmp(name, "port open license") ? 2 : 0);
#endif
		}
		else if (!strcmp(name, "port send log"))
		{
#ifdef HALO_IOS
			host_sdl_send_log_start();
#endif
		}
		else if (!strcmp(name, "port delete request"))
		{
			return gametype_edit.setup ? campaign_fail() : ui_widget_port_delete_request();
		}
		else if (!strcmp(name, "gamespy back handler") || !strcmp(name, "gamespy dismiss error"))
		{
			ui_widget_port_go_back(widget);
			*widget_deleted = TRUE;
		}
		return TRUE;
	}
}

void pc_menu_game_data_function_invoke(
	struct widget_instance *widget,
	long function)
{
	char const *name = pc_menu_game_data_input_name(function);

	if (!name)
		return;
	/* (a text field whose screen has gone: let go of, once other screens'
	functions have run a while without it shown; a long frame alone, such
	as a load's, is no sign of that, and would put an Apple TV's dialog
	away) */
	if (text_field.row && !text_field_grid && ++text_field_passes_unshown > 30 && system_milliseconds() - text_field_shown_time > 500)
		text_field_end(FALSE);
	if (!strcmp(name, "mp map list update"))
		map_list_update(widget);
	else if (!strcmp(name, "gt select list update"))
		gametype_list_update(widget);
	else if (!strcmp(name, "server settings update"))
		server_settings_update(widget);
	else if (!strcmp(name, "coop options update"))
		coop_options_update(widget);
	else if (!strcmp(name, "port password update"))
		password_screen_update(widget);
	else if (!strcmp(name, "direct ip connect update"))
		direct_ip_update(widget);
	else if (!strcmp(name, "port code update"))
		code_screen_update(widget);
	else if (!strcmp(name, "port browser filters update"))
		browser_filters_update(widget);
	else if (!strcmp(name, "gamespy screen update"))
		browser_update(widget);
	else if (!strcmp(name, "port dialog legend update"))
		dialog_legend_update(widget);
	else if (!strcmp(name, "gt edit list update"))
		gametype_edit_list_update(widget);
	else if (!strcmp(name, "get edit game settings name"))
		gametype_edit_name(widget);
	else if (!strcmp(name, "game settings lists text update"))
		gametype_option_help(widget);
	else if (!strcmp(name, "mp edit profile set rule text"))
		gametype_engine_name(widget);
	else if (!strcmp(name, "mp prof vehicles update"))
		vehicles_update(widget);
	else if (!strcmp(name, "port lobby preview update"))
		preview_update(widget);
	else if (!strcmp(name, "port lobby update"))
		lobby_update(widget);
	else if (!strcmp(name, "port teams hud state"))
		teams_hud_state_show(widget);
	else if (!strcmp(name, "port respawn state"))
		respawn_state_show(widget);
	else if (!strcmp(name, "port setting state"))
		setting_state_show(widget);
	else if (!strcmp(name, "port cloud saves status"))
		cloud_saves_status_show(widget);
	else if (!strcmp(name, "port send log status"))
		send_log_status_show(widget);
	else if (!strcmp(name, "port about version"))
		about_text_show(widget, FALSE);
	else if (!strcmp(name, "port about build"))
		about_text_show(widget, TRUE);
	else if (!strcmp(name, "port graphics state"))
		graphics_state_show(widget);
	else if (!strcmp(name, "port hub status"))
		hub_status_show(widget);
	else if (!strcmp(name, "port settings help"))
	{
		video_rows_show(widget);
		audio_rows_show(widget);
		graphics_rows_show(widget);
		settings_help(widget);
	}
	else if (!strcmp(name, "controls update menu"))
		controls_update(widget);
	else if (!strcmp(name, "3wide player profile list update"))
		profile_list_update(widget);
	else if (!strcmp(name, "port gamepad layout preview"))
		profile_gamepad_layout(widget);
}

#ifdef HALO_IOS

boolean main_port_main_menu_loaded(void);
boolean game_map_loaded(void);
void console_notice(const char *format, ...);

/* whether the main menu has been up since the app started: before that, a
link is the one the app was launched with */
static boolean menus_seen;

/* (Apple builds; sdl_platform.c too) in a network game or its lobby: a
server, or a client past searching for games */
int menu_in_network_game(void)
{
	void *client = global_network_game_client_get();

	return global_network_game_server_get() ||
		(client && network_game_client_get_state(client, NULL) != _client_state_searching);
}

/* in a game, or in a game's lobby, where leaving on a tap would be worse */
static boolean invite_waits(void)
{
	return !main_port_main_menu_loaded() || menu_in_network_game();
}

/* the interrupted screen's flow kept for Back (an invite over a screen that is itself over an invite's Direct Link
keeps the first one's) */
static void invite_return_save(void)
{
	short player;

	if (invite_return.active)
		return;
	invite_return.active = TRUE;
	invite_return.mode = multiplayer.mode;
	invite_return.player_spawn_count = player_spawn_count;
	for (player = 0; player < MAXIMUM_LOCAL_PLAYERS; player++)
		invite_return.controllers[player] = player_ui_get_single_player_local_player_controller(player);
}

/* Direct Link's screen from the menus' current screen */
static void invite_jump(struct widget_instance *screen)
{
	boolean deleted = FALSE;
	/* (already there: the screen's update takes the invite) */
	boolean open = screen->definition_tag_index != tag_loaded('DeLa', CODE_NAME);

	multiplayer.invite_jump = FALSE;
	if (open)
		invite_return_save();
	/* (from Join Game's Server Browser, whose browsing "gamespy screen
	dispose" would otherwise end only when the screen goes; from its
	FILTERS too, which keep the browsing for a return that is not next) */
	if (multiplayer.mode == _multiplayer_mode_server_browser || browser_filters_returning)
	{
		browser_filters_returning = FALSE;
		lobby_browser_end();
	}
	multiplayer.mode = _multiplayer_mode_direct_link;
	/* (as Multiplayer's "mp type menu initialize", which this skips: one
	player, as co-op's setup may have left two) */
	player_spawn_count = 1;
	player_ui_reset_single_player_local_player_controllers();
	if (open)
		ui_widget_port_open(screen, CODE_NAME, &deleted);
}

/* (Apple builds; sdl_platform.c, on the main thread) an invite was just
taken (spec D4): in the menus, Join Game > Direct Link opens and says it
connects until the host's game comes; at launch, once the main menu is up;
in a game or a lobby, a notice says where to find it afterwards */
void menu_invite_taken(void)
{
	struct widget_instance *screen = ui_widget_port_active_screen(0);

	multiplayer.invite_pending = TRUE;
	/* (a map up that is not the main menu's, before it ever was: a game
	started from init.txt, which gets the notice) */
	if (!menus_seen && !(game_map_loaded() && !main_port_main_menu_loaded()))
	{
		/* (the main menu is still loading: menu_invite_poll opens it) */
		platform_log("menus: an invite was taken; Direct Link opens once the main menu is up");
		multiplayer.invite_jump = TRUE;
		return;
	}
	if (!screen || invite_waits())
	{
		platform_log("menus: an invite was taken in a game or a lobby; told the player");
		console_notice("Invite received: open Join Game > Direct Link after this game");
		return;
	}
	platform_log("menus: an invite was taken; Direct Link opens");
	invite_jump(screen);
}

static boolean setting_online_reload(struct widget_instance *spinner, struct pc_menu_setting *setting)
{
	if (!strcmp(setting->setting, "network.online"))
		setting_load(spinner);
	return TRUE;
}

/* (Apple builds; sdl_platform.c, on the main thread) the player answered
the question with Turn On, and internet play runs: Settings' INTERNET PLAY
switch, if its screen is up, shows it */
void menu_internet_play_on(void)
{
	struct widget_instance *screen = ui_widget_port_active_screen(0);

	if (screen)
		settings_each(screen, setting_online_reload);
}

/* (Apple builds; sdl_platform.c, on the main thread) the invite's host never
answered (p2p.c's JOIN_TIMEOUT): Direct Link stops saying it connects and
shows its PASTE LINK line again, and the player is told */
void menu_join_failed(void)
{
	multiplayer.invite_pending = FALSE;
	platform_log("menus: the invite's host never answered; told the player");
	console_notice("Could not reach the host");
}

/* debug.menu_sequence: several screens captured in one launch, one after
another, each opened as the root screen once the main menu is up, left to
settle debug.menu_ready_shot frames (15 when 0) and saved as
frameNNNNN-<name>.png; a screen that will not load is logged as missing and
skipped, and the game quits after the last. Entries are name=screen,
separated by semicolons; the screen is what debug.menu_open takes. */
enum
{
	k_menu_sequence_max = 128,
	k_menu_sequence_shot_frames = 300
};

char const *pc_menu_debug_screen_name(char const *open); /* menu_tags.c */

static boolean menu_sequence_poll(void)
{
	static int state; /* 0 not read, 1 opening, 2 settling, 3 asked, 4 off */
	static char text[8192];
	static char *names[k_menu_sequence_max], *screens[k_menu_sequence_max];
	static long count, index, settle;
	static unsigned long since;
	unsigned long frame = platform_clock_frames();

	if (state == 0)
	{
		char *entry, *rest;

		snprintf(text, sizeof(text), "%s", config_string("debug.menu_sequence"));
		for (entry = strtok_r(text, ";", &rest); entry && count < k_menu_sequence_max; entry = strtok_r(NULL, ";", &rest))
		{
			char *equals = strchr(entry, '=');
			char *character;

			if (!equals || equals == entry || !equals[1])
			{
				platform_log("menus: sequence entry \"%s\" is not name=screen; skipped", entry);
				continue;
			}
			*equals = 0;
			for (character = entry; *character; character++)
			{
				if (!isalnum((unsigned char)*character) && *character != '-' && *character != '_' && *character != '.')
					*character = '_';
			}
			names[count] = entry;
			screens[count] = equals + 1;
			count++;
		}
		settle = config_integer("debug.menu_ready_shot");
		if (settle <= 0)
			settle = 15;
		state = count ? 1 : 4;
		if (count)
			platform_log("menus: sequence of %ld screens, %ld frames each", count, settle);
	}
	if (state == 4)
		return FALSE;
	if (state == 1)
	{
		if (index >= count)
		{
			platform_log("menus: sequence done at frame %lu; quitting", frame);
			state = 4;
			exit(EXIT_SUCCESS);
		}
		else if (!menu_test_network_ready())
			return TRUE;   /* (a network screen opened before networking is up shows an error instead of its list) */
		else
		{
			char const *name = pc_menu_debug_screen_name(screens[index]);

			if (!name || !ui_widget_load_by_name_or_tag(name, NONE, NULL, NONE, NONE, NONE, NONE))
			{
				platform_log("menus: sequence %s missing (%s)", names[index], screens[index]);
				index++;
			}
			else
			{
				platform_log("menus: sequence %s opened at frame %lu", names[index], frame);
				since = frame;
				state = 2;
			}
		}
	}
	else if (state == 2 && frame - since >= (unsigned long)settle)
	{
		platform_ready_screenshot_request_named(names[index]);
		since = frame;
		state = 3;
	}
	else if (state == 3)
	{
		if (platform_ready_screenshot_taken())
			platform_log("menus: sequence %s saved at frame %lu", names[index], frame);
		else if (frame - since < k_menu_sequence_shot_frames)
			return TRUE;
		else
			platform_log("menus: sequence %s never saved", names[index]);
		index++;
		state = 1;
	}
	return TRUE;
}

/* debug.menu_ready_shot (frames): a menu capture waits for the menus rather
than a fixed time. Once a screen is up, "menus: ready" is logged; after that
many frames one frame is saved (frameNNNNN-ready.png) and the game quits. */
static void menu_ready_shot_poll(void)
{
	static int state; /* 0 waiting, 1 settling, 2 asked for the frame, 3 off */
	static unsigned long ready_frame;
	static long settle = -1;
	unsigned long frame = platform_clock_frames();

	if (settle < 0)
		settle = config_integer("debug.menu_ready_shot");
	if (settle <= 0 || state == 3)
		return;
	if (state == 0)
	{
		ready_frame = frame;
		state = 1;
		platform_log("menus: ready at frame %lu; the ready shot waits %ld frames", frame, settle);
	}
	else if (state == 1 && frame - ready_frame >= (unsigned long)settle)
	{
		platform_ready_screenshot_request();
		state = 2;
	}
	else if (state == 2 && platform_ready_screenshot_taken())
	{
		platform_log("menus: ready shot saved at frame %lu; quitting", frame);
		state = 3;
		exit(EXIT_SUCCESS);
	}
}

/* "menus: screen up <name> at frame N" each time the active screen is a new instance (a screen loaded, or an earlier one
reloaded), and "menus: screen down at frame N" when none is active: the capture harness reads them to know a shot was taken with
its screen active, with any input (pointer runs set no debug.menu_ready_shot). An instance is its address, definition tag
and creation time, so a widget reallocated at a freed one's address is still new. Local player 0's screen only (a split-screen
pause menu of players 2 to 4 is not logged). One compare per pump, no per-frame lines. "Active" is when the instance becomes the
active one, before a frame with it is presented. */
static void menu_screen_up_log(void)
{
	static struct widget_instance *last_screen;
	static long last_tag = NONE, last_created;
	static boolean pending_logged;
	struct widget_instance *screen = ui_widget_port_active_screen(0);

	/* the difficulty list drawn over a queued map change is a level about to start under it (the capture harness fails on this line) */
	if (screen && main_port_map_change_pending())
	{
		char const *up_name = tag_get_name(screen->definition_tag_index);

		if (!pending_logged && up_name && strstr(up_name, "difficulty_select"))
		{
			pending_logged = TRUE;
			platform_log("menus: map change pending under %s at frame %lu", up_name, platform_clock_frames());
		}
	}
	else
		pending_logged = FALSE;
	if (screen == last_screen && (!screen ||
		(screen->definition_tag_index == last_tag && screen->creation_time == last_created)))
		return;
	last_screen = screen;
	last_tag = screen ? screen->definition_tag_index : NONE;
	last_created = screen ? screen->creation_time : 0;
	if (screen)
	{
		char const *name = tag_get_name(screen->definition_tag_index);

		platform_log("menus: screen up %s at frame %lu", name ? name : "?", platform_clock_frames());
	}
	else
		platform_log("menus: screen down at frame %lu", platform_clock_frames());
}

/* (Apple builds; every pump, sdl_platform.c) the jump a link at launch is
waiting for, once the main menu's screen is up */
void menu_invite_poll(void)
{
	struct widget_instance *screen;

	menu_screen_up_log();   /* before the gate: a game's start and end are logged too */
#ifdef HALO_IOS
	duo_notice_poll();
#endif
	if (!main_port_main_menu_loaded())
		return;
	menus_seen = TRUE;
	if (ui_widget_port_active_screen(0))
	{
		posix_invite_menu_ready();
		if (!menu_sequence_poll())
			menu_ready_shot_poll();
	}
	if (!multiplayer.invite_jump)
		return;
	screen = ui_widget_port_active_screen(0);
	if (screen && !invite_waits())
	{
		platform_log("menus: the main menu is up; Direct Link opens for the invite");
		invite_jump(screen);
	}
}
#endif
