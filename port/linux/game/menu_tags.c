/*
MENU_TAGS.C

The menus written in XML (halo_menus.h, read by port/linux/src/menu_files.c),
built into the tags the game's widgets are made of when ui.map has loaded
(scenario_tags_load), and added to its tag table: a widget definition
('DeLa') for each <widget>, a unicode string list ('ustr') for each
<strings> and each widget's own text, and a bitmap group ('bitm') for each
<bitmap>, whose textures are drawn from their PNGs (menu_art_texture,
xbox_textures.c). The game's widgets then run them as their own:
main_screen_shell_load opens pc_menus_root_name()'s.

Each name the files use is looked up here: our widgets (named pc\<name>),
the map's tags (a path, with its backslashes), the game's event handler and
game data functions, and the port's own (menu_functions.c, from
PC_MENU_FUNCTION_BASE), which include the PC version's (most of which do
nothing yet). Its mouse events are kept, though this engine never sends
them (the port's mouse support clicks with A). Anything that does not resolve, or that the widget
code would stop the game for (a spinner's children, a list from strings
with children), is logged with its file and line and nothing is added: the
game keeps its own menus.

The tag table cannot grow where it is (the tags' names follow it), so it
is copied, with ours after it; every existing tag keeps its index. All of it
is let go in scenario_tags_unload, before the next map's tags load.

A multiplayer map gets them too, for its in-game pause menu's SETTINGS
(pause_patch): there the map's tags they name that it has not (ui.map's
pictures, sounds and screens) are none, a missing picture drawn blank, and
no screen pauses the game (a network game's clock runs on).
*/

#include "cseries.h"
#include "bitmaps/bitmap_group.h"
#include "tag_files/tag_groups.h"
#include "text/text_group.h"
#include "rasterizer/xbox/rasterizer_xbox_hardware_bitmaps.h"

#include "halo_menus.h"
#include "../../runtime/include/host_log_private.h"
#include "menu_equivalence.h"
#include "menu_live_rows.h"
#include "menu_geometry.h"
#include "halo_menu_meta.h"
#include "../../runtime/include/halo_ui_chip_row.h"
#include "menu_edit_begin.h"
#include "../../runtime/menu_picture_upscaled.h"

#include <stdlib.h>
#include <string.h>

#include "../include/halo_development_hooks.h"

/* the platform layer's (port/linux/src) */
void platform_log(char const *format, ...);
char const *config_string(char const *name);
long config_integer(char const *name);
int platform_display_resolutions(long *widths, long *heights, int maximum);
int platform_window_sizes(long *widths, long *heights, int maximum);

/* the game's network server (this machine hosts: network_game_globals.c) */
void *global_network_game_server_get(void);

/* cache_files.c's (port) */
void *cache_files_tag_instances(long *count);
void cache_files_set_tag_instances(void *instances, long count);

/* the game's (port) */
char *tag_get_name(long tag_index);
char const *ui_widget_event_handler_function_name(long function_index);

void menu_tags_loaded(char const *map_name);
void menu_tags_unloaded(void);
char const *pc_menus_root_name(void);
char const *pc_menu_debug_screen_name(char const *open);
char const *pc_menu_function_name(long function_index);
char const *pc_menu_game_data_input_name(long function_index);
boolean pc_menu_tag(long tag_index);
boolean pc_menu_row_tall(long tag_index);
short pc_menu_list_window(long tag_index);
boolean pc_menu_patch_list_index(long list_tag, long row_tag, short *description);
boolean pc_menu_patch_row_help(long list_tag, long row_tag, short *help, short *length);
boolean pc_menu_frame_placement(struct bitmap_data const *bitmap, short *x, short *y, short *width, short *height);
void *_texture_cache_bitmap_get_hardware_format(struct bitmap_data *bitmap, boolean block, boolean load);

/* ui.map's bitmaps that the in-game menus draw from the player's cache where a game map lacks them (a <frame> with
a cache), not yet saved there: saved by the main menu update (pc_menu_art_extract) */
#define MAXIMUM_EXTRACTIONS 16
static struct
{
	struct bitmap_data *bitmap;
	char const *path;
} extractions[MAXIMUM_EXTRACTIONS];
static long extraction_count;
static boolean menu_pictures_pending;

/* Whether a picture frame of ui.map's wants saving into the player's cache: it is not saved, or was saved from the
original and the upscaler has made a larger one since (halo_menus_art_needs_save). Frames without a map or a cache are
not pictures to save. The main-menu extraction and the launch warm below ask the same question. */
static boolean frame_wants_save(
	struct halo_menu_frame const *frame)
{
	return frame->map && frame->cache && halo_menus_art_needs_save(frame->cache);
}


/* The native Mac's DISPLAY choice follows the window between displays.
Keep its UTF-16 backing stable so an open spinner sees the new label. */
static char display_rate_label[32];
static unsigned short display_rate_unicode[32];

int pc_menu_display_rate_refresh(void)
{
#ifdef HALO_IOS
	int host_sdl_display_max_fps(void);
	int fps = host_sdl_display_max_fps();

	if (fps > 0)
	{
		snprintf(display_rate_label, sizeof(display_rate_label), "DISPLAY (%d HZ)", fps);
		halo_menus_utf16(display_rate_label, display_rate_unicode, NUMBEROF(display_rate_unicode));
	}
	return fps;
#else
	return 0;
#endif
}

/* ---------- constants */

#define PC_MENU_TAG_PREFIX "pc\\"
/* the multiplayer maps' widget collection, whose pause screens pause_patch
adds to */
#define MULTIPLAYER_COLLECTION "ui\\shell\\multiplayer"
/* the tags pause_patch adds: two buttons and their texts */
#define PAUSE_PATCH_TAGS 4
/* what a frame of ui.map's is drawn as in a game map, which has not got it */
#define BLANK_PNG "pictures/port/blank__0.png"
#define UI_WIDGET_DEFINITION_TAG 'DeLa'
#define UNICODE_STRING_LIST_TAG 'ustr'
#define FONT_TAG 'font'
#define SOUND_TAG 'snd!'
#define MAXIMUM_STRINGS 64
#define MAXIMUM_TEXT 2048
/* the size of a menu bitmap's D3D texture, which only stands for its PNG */
#define PLACEHOLDER_SIZE 4

enum
{
	_bitmap_type_2d = 0,
	_bitmap_format_a8r8g8b8 = 11,
	_bitmap_has_power_of_two_dimensions_bit = 0,
};

enum
{
	_event_handler_close_current_widget_bit = 0,
	_event_handler_close_other_widget_bit,
	_event_handler_close_all_widgets_bit,
	_event_handler_open_widget_bit,
	_event_handler_reload_self_bit,
	_event_handler_reload_other_widget_bit,
	_event_handler_give_focus_to_widget_bit,
	_event_handler_run_function_bit,
	_event_handler_replace_self_with_widget_bit,
	_event_handler_go_back_to_previous_widget_bit,
	_event_handler_run_scenario_script_bit,
	_event_handler_try_to_branch_on_failure_bit,
};

enum
{
	_widget_type_container,
	_widget_type_text_box,
	_widget_type_spinner_list,
	_widget_type_column_list,
};

enum
{
	_list_items_generated_from_string_list_tag_bit = 1,
};

enum
{
	_child_widget_use_custom_controller_index_bit = 0,
};

/* ---------- structures */

struct cache_file_tag_instance
{
	long group_tag;
	long parent_group_tags[2];
	long tag_index;
	char *name;
	void *base_address;
	unsigned long unused[2];
};

/* (the sizes are the guest's, of 32-bit pointers: tools/test_menu_patches.py
builds this file for the Mac it runs on, MENU_TAGS_PROBE) */
#ifndef MENU_TAGS_PROBE
typedef char verify_cache_file_tag_instance_size[
	sizeof(struct cache_file_tag_instance) == 0x20 ? 1 : -1];
#endif

/* the widget definition, as ui_widget.c has it */
struct ui_widget_event_handler_reference
{
	long flags;
	short event_type;
	short function;
	struct tag_reference widget_tag;
	struct tag_reference sound_effect;
	char script[32];
};

struct ui_widget_child_reference
{
	struct tag_reference widget_tag;
	char name[32];
	long flags;
	short custom_controller_index;
	short vertical_offset;
	short horizontal_offset;
	byte unknown03A[0x50 - 0x3A];
};

struct ui_widget_conditional_reference
{
	struct tag_reference widget_tag;
	char name[32];
	long flags;
	short custom_controller_index;
	byte unknown036[0x50 - 0x36];
};

struct ui_widget_search_and_replace_reference
{
	char search_string[32];
	short replace_function;
};

struct ui_widget_game_data_input_reference
{
	short function;
	byte unknown002[0x24 - 0x02];
};

struct ui_widget_definition
{
	short type;
	short controller_index;
	char name[32];
	rectangle2d bounds;
	long flags;
	long milliseconds_to_auto_close;
	long auto_close_fade_time;
	struct tag_reference background_bitmap;
	struct tag_block game_data_inputs;
	struct tag_block event_handlers;
	struct tag_block search_and_replace_functions;
	byte unknown06C[0xEC - 0x6C];
	struct tag_reference text_label_string_list;
	struct tag_reference text_font;
	real_argb_color text_color;
	short justification;
	word text_box_flags;
	/* port: the text's scale in percent (0 = 100); the disc's tags leave these bytes zero */
	short text_scale_percent;
	byte unknown122[0x12E - 0x122];
	short string_list_index;
	short horizontal_offset;
	short vertical_offset;
	byte unknown134[0x150 - 0x134];
	long list_flags;
	struct tag_reference list_header_bitmap;
	struct tag_reference list_footer_bitmap;
	rectangle2d list_header_bounds;
	rectangle2d list_footer_bounds;
	byte unknown184[0x1A4 - 0x184];
	struct tag_reference extended_description_widget;
	byte unknown1B4[0x2D4 - 0x1B4];
	struct tag_block conditional_widgets;
	byte unknown2E0[0x3E0 - 0x2E0];
	struct tag_block child_widgets;
};

#ifndef MENU_TAGS_PROBE
typedef char verify_ui_widget_event_handler_reference_size[
	sizeof(struct ui_widget_event_handler_reference) == 0x48 ? 1 : -1];
typedef char verify_ui_widget_child_reference_size[
	sizeof(struct ui_widget_child_reference) == 0x50 ? 1 : -1];
typedef char verify_ui_widget_conditional_reference_size[
	sizeof(struct ui_widget_conditional_reference) == 0x50 ? 1 : -1];
typedef char verify_ui_widget_search_and_replace_reference_size[
	sizeof(struct ui_widget_search_and_replace_reference) == 0x22 ? 1 : -1];
typedef char verify_ui_widget_game_data_input_reference_size[
	sizeof(struct ui_widget_game_data_input_reference) == 0x24 ? 1 : -1];
typedef char verify_ui_widget_definition_text_color_offset[
	offsetof(struct ui_widget_definition, text_color) == 0x10C ? 1 : -1];
typedef char verify_ui_widget_definition_text_scale_percent_offset[
	offsetof(struct ui_widget_definition, text_scale_percent) == 0x120 ? 1 : -1];
typedef char verify_ui_widget_definition_list_flags_offset[
	offsetof(struct ui_widget_definition, list_flags) == 0x150 ? 1 : -1];
typedef char verify_ui_widget_definition_conditional_widgets_offset[
	offsetof(struct ui_widget_definition, conditional_widgets) == 0x2D4 ? 1 : -1];
typedef char verify_ui_widget_definition_size[
	sizeof(struct ui_widget_definition) == 0x3EC ? 1 : -1];
#endif

/* a frame of ui.map's that a menu file scales: where in its widget, and at
what size, it is drawn (pc_menu_frame_placement) */
struct menu_frame_placement
{
	struct bitmap_data const *bitmap;
	short x, y;
	short width, height;
};

/* a patched list's row and its description's number */
struct menu_patch_index
{
	long list_tag;
	long row_tag;
	short description;
	/* the description the row shows while it is disabled (alternate=), or NONE */
	short alternate;
	/* the row's first line in the list's description text, or NONE, and its number of lines (one a
	value, or one for the whole row) */
	short help, help_length;
};

/* a spinner bound to a setting (menu_functions.c) */
struct pc_menu_setting
{
	long definition_index;
	char const *setting;
	long value_count;
	char const *values[MAXIMUM_STRINGS];
	short loaded_index;
};

/* ---------- globals */

/* the names the files may use, by their values */
static char const *const event_names[] =
{
	"a", "b", "x", "y", "black", "white", "left_trigger", "right_trigger",
	"up", "down", "left", "right", "start", "back", "left_thumb", "right_thumb",
	"stick_up", "stick_down", "stick_left", "stick_right",
	"right_stick_up", "right_stick_down", "right_stick_left", "right_stick_right",
	"created", "deleted",
	/* (the PC version's, which this engine never sends) */
	"get_focus", "lose_focus", "left_mouse", "middle_mouse", "right_mouse", "double_click", "custom_activation",
	"post_render",
};

static char const *const widget_flag_names[] =
{
	"pass_unhandled_to_focused_child", "pause_game", "flash_bitmap", "up_down_tabs_children",
	"left_right_tabs_children", "up_down_tabs_items", "left_right_tabs_items", "no_focused_child",
	"pass_unhandled_to_all_children", "render_any_controller", "pass_handled_to_all_children",
	"main_menu_if_no_history", "tag_controller_index", "nifty_fx", "no_history",
	/* (the PC version's, which this engine has no use for) */
	"force_handle_mouse", "no_widescreen_fill",
};

static char const *const widget_type_names[] = { "container", "text", "spinner", "column_list" };
static char const *const list_flag_names[] = { "items_in_code", "items_from_strings", "one_tooltip", "single_preview" };
/* (no "wrap": a text box two lines tall wraps at words as it draws, in the box it draws in, so a file that still
names the retired flag gets "there is no flag wrap". "bottom" is the menus' own, past the map's four: the text's last
line sits at the box's foot, ui_widget.c _text_box_port_bottom_bit) */
static char const *const text_flag_names[] = { "editable", "password", "flashing", "no_focus_test", "bottom" };
static char const *const align_names[] = { "left", "right", "center" };
/* (build_number and pid are the PC version's, which this engine has not) */
static char const *const replace_names[] = { "none", "controller", "build_number", "pid" };

/* the game data functions, as the tags name them
(ui_widget_game_data_input_functions.c) */
static char const *const game_data_input_names[] =
{
	"NULL", "player settings menu update desc", "unused", "playlist settings menu update desc",
	"gametype select menu update desc", "multiplayer type menu update desc", "solo level select update",
	"difficulty menu update desc", "build number textbox only", "server list update",
	"network pregame status update", "splitscreen pregame status update", "net splitscreen prejoin players",
	"mp profile list update", "3wide player profile list update", "plyr prof edit select menu upd8",
	"player profile small menu update", "game settings lists text update", "solo game objective text",
	"color picker update", "game settings lists pic update", "main menu fake animate",
	"mp level select update", "get active plyr profile name", "get edit plyr profile name",
	"get edit game settings name", "get active plyr profile color", "mp set textbox map name",
	"mp set textbox game ruleset", "mp set textbox teams noteams", "mp set textbox score limit",
	"mp set textbox score limit type", "mp set bitmap for map", "mp set bitmap for ruleset",
	"mp set textbox", "mp edit profile set rule text", "system link status check", "mp game directions",
	"teams no teams bitmap update", "warn if diff will nuke saved game", "dim if no net cable",
};

/* the port's event handler functions (menu_functions.c), from
PC_MENU_FUNCTION_BASE: its own, then the PC version's that the Xbox's have
not (as its tags name them), then its own of the Xbox's names, which our
widgets run instead of the Xbox's (those take the Xbox's widgets: a spinner
of levels, the difficulty list itself) */
static char const *const port_function_names[] =
{
	"port quit game", "port setting load", "port setting save",
	"exit gracefully to xbox dashboard", "pause game invert pitch", "start new coop game",
	"pause game invert spinner get", "pause game invert spinner set", "main menu quit game",
	"mouse emit accept event", "mouse emit back event", "mouse emit dpad left event",
	"mouse emit dpad right event", "mouse spinner 3wide click", "controls screen init", "video screen init",
	"controls begin binding", "gamespy screen init", "gamespy screen dispose", "gamespy select header",
	"gamespy select item", "gamespy select button", "plr prof init mouse set", "plr prof change mouse set",
	"plr prof init audio set", "plr prof change audio set", "plr prof change video set",
	"controls screen dispose", "controls screen change set", "mouse emit x event", "gamepad screen init",
	"gamepad screen dispose", "gamepad screen change gamepads", "gamepad screen select item",
	"mouse screen defaults", "audio screen defaults", "video screen defaults", "controls screen defaults",
	"profile set edit begin", "profile manager delete", "profile manager select", "gamespy dismiss error",
	"server settings init", "ss edit server name", "ss edit server password", "ss start game",
	"video test dialog init", "video test dialog dispose", "video test dialog accept",
	"gamespy dismiss filters", "gamespy update filter settings", "gamespy back handler",
	"mouse spinner 1wide click", "controls back handler", "controls advanced launch", "controls advanced ok",
	"mp pause menu open", "mp game options open", "mp choose team", "mp prof init vehicle options",
	"mp prof save vehicle options", "single prev cl item activated", "mp prof init teamplay options",
	"mp prof save teamplay options", "mp game options choose", "emit custom activation event",
	"plr prof cancel audio set", "plr prof init network options", "plr prof save network options",
	"gamespy get patch", "video screen dispose", "campaign menu init", "campaign menu continue",
	"load game menu init", "load game menu dispose", "load game menu activated", "solo menu save checkpoint",
	"mp type set mode",
	"port map grid left", "port map grid right", "port map grid up", "port map grid down", "direct ip connect init",
	"direct ip connect go", "direct ip edit field", "network settings edit a port", "network settings defaults",
	"load game menu delete request", "load game menu delete finish",
	"port settings save", "port settings defaults", "controls binding slot",
	"color picker menu initialize", "color picker menu dispose", "color picker select color",
	"player profile list initialize", "player profile list dispose", "request del player profile",
	"final del player profile",
	"ss copy invite", "join controller to mp game", "mp level list initialize", "mp level list dispose",
	"mp level select", "mp profiles list initialize", "mp profiles list dispose", "mp profile set for game",
	"port lobby preview join",
	"port browser join big confirm", "port browser join big back",
	"port list detail rows up", "port list detail rows down", "port list detail detail left",
	"port list detail rows left", "port list detail rows right", "port list detail rows select",
	"port browser filters reset", "port browser filters open", "port browser ip open", "port browser create",
	"port setup edit",
	"port map list back",
	"port pause end game",
	"port lobby open", "port lobby add player", "port lobby join", "port lobby leave",
	"port lobby team left", "port lobby team right", "port lobby scroll up", "port lobby scroll down",
	"port lobby player list initialize", "port lobby player choose",
	"port lobby preview add", "port lobby preview leave",
	/* (the gametype editor's: the Xbox's walk their rows by place, which the
	PC version's screens changed) */
	"mp profile begin editing", "mp profile save changes", "request del playlist profile", "final del playlist profile",
	"mp profile init game options", "mp profile set game options", "mp profile init respawn options",
	"mp profile set respawn options", "mp profile init teams hud", "mp profile set teams hud",
	"mp profile init weapons", "mp profile set weapons",
	"mp profile init game engine", "mp profile set game engine", "mp profile init ctf rules",
	"mp profile init koth rules", "mp profile init slayer rules", "mp profile init oddball rules",
	"mp profile init racing rules", "mp profile init player opts", "mp profile init item options",
	"mp profile init indicator opts", "mp profile set ctf rules", "mp profile set koth rules",
	"mp profile set slayer rules", "mp profile set oddball rules", "mp profile set racing rules",
	"mp profile set player options", "mp profile set item options", "mp profile set indicator opts",
	/* (Settings' OK: the Xbox's fails when the profile has no changes, the
	settings' screens having written theirs to config.toml) */
	"player profile save changes",
	/* (the server browser's password screen) */
	"port password init", "port password edit", "port password join", "port password back", "port password togglehide",
	/* (Settings begins editing after its new profile is created) */
	"new campaign decision",
	/* (Direct Link's ENTER CODE screen: a join code or an invite link) */
	"port code open", "port code init", "port code edit", "port code join", "port code back",
	/* (the lobby's Y: the invite link in the share sheet, Apple builds) */
	"port lobby share",
	/* (the Apple TV's DELETE PROFILE and DELETE GAMETYPE rows: the one being edited is the one the Xbox's
	confirmation deletes) */
	"port delete request", "port delete finish",
	/* (the Xbox look's Item Options rows the Xbox's functions have no fields for: map weapons, loadout) */
	"port option row init", "port option row save",
	"coop options save",
	/* (the Xbox look's co-op rows apply each change) */
	"coop options changed",
	/* (the About screen's SEND LOG row) */
	"port send log",
	/* (the About screen's website row) */
	"port open website", "port open privacy", "port open license",
	"coop options init",
	/* Server Setup opens the stock gametype editor without editing a saved profile. */
	"close if not editing profile", "mp profile change name", "mp profile end editing",
	"port setting changed", "port settings close", "port settings defaults apply",
	"port setting preview", "port setting revert",
	"port controls init", "port controls defaults",
	/* (a chip row's, LAYOUTS.md "chip row") */
	"port chip select", "port chip row leave", "port chip row up", "port chip row back",
};

/* the PC version's game data functions that the Xbox's have not, from
PC_MENU_FUNCTION_BASE (menu_functions.c) */
static char const *const port_game_data_input_names[] =
{
	"pause game set textbox inverted", "dim unless two controllers", "controls update menu",
	"video menu update", "gamespy screen update", "port browser filters update", "common button bar update", "gamepad update menu",
	"server settings update", "audio menu update", "mp prof vehicles update",
	"mp map list update", "gt select list update", "gt edit list update", "load game list update",
	"direct ip connect update", "network settings update",
	"port respawn state", "port setting state", "port teams hud state", "port cloud saves status", "port graphics state", "port hub status", "port settings help", "color picker update", "3wide player profile list update", "port lobby update",
	"port lobby preview update",
	/* (the gametype editor's: the Xbox's stops the game on the buttons'
	row; the Xbox's read only player_ui's gametype, not Server Setup's) */
	"game settings lists text update", "get edit game settings name", "mp edit profile set rule text",
	"port password update",
	/* (the profile settings' picture: the Xbox's of the button settings,
	on Gamepad Setup's row) */
	"port gamepad layout preview",
	/* (Direct Link's ENTER CODE screen) */
	"port code update",
	"coop options update",
	/* (the About screen's version and build) */
	"port about version", "port about build", "port send log status",
	"port dialog legend update",
};

static struct
{
	/* what is let go when the map unloads */
	void **blocks;
	long block_count;
	struct bitmap_data **bitmaps;
	long bitmap_count;
	struct menu_frame_placement *placements;
	long placement_count;
	struct cache_file_tag_instance *original_instances;
	long original_count;
	struct pc_menu_setting *settings;
	long setting_count;
	/* the patched lists' rows, each with its description's number (NONE:
	none), which their descriptions are shown by (pc_menu_patch_list_index) */
	struct menu_patch_index *patch_indices;
	long patch_index_count;
	/* what the menus' data says of a widget, by tag (halo_menu_meta.h): a standard tall row (row="tall", and the
	map's rows a patch made tall), a list's window of rows (visible_rows=), what a list's children draw focus as (focus=) */
	struct halo_menu_meta *meta;
	long meta_count;
	boolean loaded;
} menu_tags;

/* the build under way */
static struct
{
	struct halo_menus const *menus;
	long first_index;
	long first_salt;
	long next;
	/* the tags counted for the table: next stays at most this */
	long total;
	/* each widget's, bitmap's and string list's tag index, and each
	widget's own text's and strings' (NONE: none) */
	long *widget_tags;
	long *bitmap_tags;
	long *strings_tags;
	long *text_tags;
	long *spinner_tags;
	boolean failed;
	/* a multiplayer map's build (the pause menu's SETTINGS): what the map
	has not got is none, not a failure */
	boolean game_map;
} build;

/* ---------- private code */

/* (the game's allocator, which malloc and free are here: cseries.h) */
static void *allocate(long size)
{
	void *block = malloc(size > 0 ? size : 1);

	if (!block)
	{
		build.failed = TRUE;
		return NULL;
	}
	memset(block, 0, size > 0 ? size : 1);
	{
		void **blocks = realloc(menu_tags.blocks, (menu_tags.block_count + 1) * sizeof(*menu_tags.blocks));

		if (!blocks)
		{
			free(block);
			build.failed = TRUE;
			return NULL;
		}
		menu_tags.blocks = blocks;
	}
	menu_tags.blocks[menu_tags.block_count++] = block;
	return block;
}

static void problem(char const *file, long line, char const *message, char const *detail)
{
	if (!build.failed)
		halo_menus_log(file, line, message, detail);
	build.failed = TRUE;
}

static long name_index(char const *name, char const *const *names, long count)
{
	long index;

	for (index = 0; name && index < count; index++)
	{
		if (!strcmp(name, names[index]))
			return index;
	}
	return NONE;
}

/* the bits of the space-separated names */
static long flags_parse(char const *text, char const *const *names, long count, char const *file, long line)
{
	long flags = 0;

	while (text && *text)
	{
		char word[64];
		long length, bit;

		text += strspn(text, " \t\r\n");
		length = (long)strcspn(text, " \t\r\n");
		if (!length)
			break;
		if (length >= (long)sizeof(word))
			length = sizeof(word) - 1;
		memcpy(word, text, length);
		word[length] = 0;
		text += strcspn(text, " \t\r\n");
		bit = name_index(word, names, count);
		if (bit == NONE)
			problem(file, line, "there is no flag", word);
		else
			flags |= 1L << bit;
	}
	return flags;
}

static void reference_clear(struct tag_reference *reference, long group_tag)
{
	reference->group_tag = group_tag;
	reference->name = "";
	reference->name_length = 0;
	reference->index = NONE;
}

/* a reference to a tag of ours not yet in the table (a patch's row and its text, which instance_set writes once
the patch is made): no name, which the table cannot give it yet */
static void reference_set_pending(struct tag_reference *reference, long group_tag, long tag_index)
{
	reference->group_tag = group_tag;
	reference->name = "";
	reference->name_length = 0;
	reference->index = tag_index;
}

static void reference_set(struct tag_reference *reference, long group_tag, long tag_index)
{
	if (tag_index == NONE)
	{
		reference_clear(reference, group_tag);
		return;
	}
	reference->group_tag = group_tag;
	reference->name = (char *)tag_get_name(tag_index);
	reference->name_length = (long)strlen(reference->name);
	reference->index = tag_index;
}

static long find(char const *name, long count, char const *(*name_of)(long))
{
	long index;

	for (index = 0; name && index < count; index++)
	{
		if (!strcmp(name_of(index), name))
			return index;
	}
	return NONE;
}

static char const *widget_name(long index) { return build.menus->widgets[index].name; }
static char const *bitmap_name(long index) { return build.menus->bitmaps[index].name; }
static char const *strings_name(long index) { return build.menus->string_lists[index].name; }

static long widget_named(char const *name)
{
	return find(name, build.menus->widget_count, widget_name);
}

static long map_tag(long group_tag, char const *name, char const *file, long line)
{
	long index = tag_loaded(group_tag, name);

	/* (a game map has few of ui.map's: those are none) */
	if (index == NONE && !build.game_map)
		problem(file, line, "the map has no tag", name);
	return index;
}

/* the map's own bitmap for one of ours the menus declare stands in for the whole of it (a <bitmap whole="true">:
a single frame of the map's, with a png for a map that has not got it), where the map has it: every frame of it,
and its name, which custom_edition_maps.c knows its level pictures by; else NONE */
static long whole_map_bitmap(long bitmap)
{
	struct halo_menu_bitmap const *source = &build.menus->bitmaps[bitmap];
	struct halo_menu_frame const *frame;

	if (!source->whole)
		return NONE;
	if (source->frame_count != 1 || !build.menus->frames[source->first_frame].map)
	{
		problem(source->file, source->line, "a whole bitmap has one frame, of a map's bitmap:", source->name);
		return NONE;
	}
	frame = &build.menus->frames[source->first_frame];
	return tag_loaded(BITMAP_GROUP_TAG, frame->map);
}

/* a tag: the map's by its path (with a backslash), else one of ours */
static long tag_named(long group_tag, char const *name, char const *file, long line)
{
	long index = NONE;

	if (strchr(name, '\\'))
		return map_tag(group_tag, name, file, line);
	switch (group_tag)
	{
	case UI_WIDGET_DEFINITION_TAG:
		index = widget_named(name);
		index = index == NONE ? NONE : build.widget_tags[index];
		break;
	case BITMAP_GROUP_TAG:
		index = find(name, build.menus->bitmap_count, bitmap_name);
		if (index != NONE && whole_map_bitmap(index) != NONE)
			return whole_map_bitmap(index);
		index = index == NONE ? NONE : build.bitmap_tags[index];
		break;
	case UNICODE_STRING_LIST_TAG:
		index = find(name, build.menus->string_list_count, strings_name);
		index = index == NONE ? NONE : build.strings_tags[index];
		break;
	}
	if (index == NONE)
		problem(file, line, "there is nothing named", name);
	return index;
}

/* an event handler function by its name (the port's, else the game's), or
NONE */
static long function_lookup(char const *name)
{
	char const *function_name;
	long index;

	index = name_index(name, port_function_names, NUMBEROF(port_function_names));
	if (index != NONE)
		return PC_MENU_FUNCTION_BASE + index;
	for (index = 0; (function_name = ui_widget_event_handler_function_name(index)) != NULL; index++)
	{
		if (!strcmp(name, function_name))
			return index;
	}
	return NONE;
}

static long function_index(char const *name, char const *file, long line)
{
	long index = function_lookup(name);

	if (index == NONE)
		problem(file, line, "there is no event handler function", name);
	return index;
}

static long game_data_input_index(char const *name, char const *file, long line)
{
	long index;

	/* (ours first, as for the event handlers) */
	index = name_index(name, port_game_data_input_names, NUMBEROF(port_game_data_input_names));
	if (index != NONE)
		return PC_MENU_FUNCTION_BASE + index;
	index = name_index(name, game_data_input_names, NUMBEROF(game_data_input_names));
	if (index != NONE)
		return index;
	problem(file, line, "there is no game data input", name);
	return NONE;
}

/* Stock Xbox widgets keep numeric function references. In Server Setup,
route the editor's profile-dependent functions through the copy-aware handlers. */
long pc_menu_setup_event_function(long function)
{
	extern boolean pc_menu_gametype_setup_active(void);
	char const *name;
	long index;

	if (!pc_menu_gametype_setup_active() || function >= PC_MENU_FUNCTION_BASE)
		return function;
	name = ui_widget_event_handler_function_name(function);
	if (!name || (strncmp(name, "mp prof", 7) && strcmp(name, "close if not editing profile")))
		return function;
	index = name ? name_index(name, port_function_names, NUMBEROF(port_function_names)) : NONE;
	return index == NONE ? function : PC_MENU_FUNCTION_BASE + index;
}

long pc_menu_setup_data_function(long function)
{
	extern boolean pc_menu_gametype_setup_active(void);
	long index;

	if (!pc_menu_gametype_setup_active() || function < 0 || function >= NUMBEROF(game_data_input_names))
		return function;
	if (strcmp(game_data_input_names[function], "get edit game settings name") &&
		strcmp(game_data_input_names[function], "mp edit profile set rule text") &&
		strcmp(game_data_input_names[function], "game settings lists text update"))
		return function;
	index = name_index(game_data_input_names[function], port_game_data_input_names,
		NUMBEROF(port_game_data_input_names));
	return index == NONE ? function : PC_MENU_FUNCTION_BASE + index;
}

static long hex_digit(char character)
{
	if (character >= '0' && character <= '9')
		return character - '0';
	if (character >= 'a' && character <= 'f')
		return character - 'a' + 10;
	if (character >= 'A' && character <= 'F')
		return character - 'A' + 10;
	return NONE;
}

/* "#RRGGBB" or "#AARRGGBB" */
static boolean parse_color(char const *text, real_argb_color *color)
{
	long length = text ? (long)strlen(text) : 0;
	long components[4] = { 255, 0, 0, 0 };
	long index;

	if ((length != 7 && length != 9) || text[0] != '#')
		return FALSE;
	for (index = 0; index < (length - 1) / 2; index++)
	{
		long high = hex_digit(text[1 + 2 * index]), low = hex_digit(text[2 + 2 * index]);

		if (high == NONE || low == NONE)
			return FALSE;
		components[length == 7 ? index + 1 : index] = high * 16 + low;
	}
	color->alpha = components[0] / 255.0f;
	color->red = components[1] / 255.0f;
	color->green = components[2] / 255.0f;
	color->blue = components[3] / 255.0f;
	return TRUE;
}

/* "top left bottom right" */
static void parse_bounds(char const *text, rectangle2d *bounds, char const *file, long line)
{
	long top, left, bottom, right;
	char extra;

	if (text && sscanf(text, "%ld %ld %ld %ld %c", &top, &left, &bottom, &right, &extra) == 4)
	{
		bounds->y0 = (short)top;
		bounds->x0 = (short)left;
		bounds->y1 = (short)bottom;
		bounds->x1 = (short)right;
	}
	else if (text)
	{
		problem(file, line, "bounds are \"top left bottom right\":", text);
	}
}

/* a 'ustr' of the strings */
static void *string_list_build(char const *const *strings, long count)
{
	struct string_list *list = allocate(sizeof(struct string_list));
	struct string_list_entry *entries = allocate(count * sizeof(struct string_list_entry));
	long index;

	if (!list || !entries)
		return list;
	list->strings.count = count;
	list->strings.address = entries;
	for (index = 0; index < count; index++)
	{
		long length = (long)strlen(strings[index]);
		unsigned short *characters = allocate((length * 2 + 2) * sizeof(unsigned short));
		long written;

		if (!characters)
			return list;
		written = halo_menus_utf16(strings[index], characters, length * 2 + 2);
		entries[index].string.size = written * (long)sizeof(unsigned short);
		entries[index].string.address = characters;
	}
	return list;
}

/* the "|"-separated pieces of text, copied (at most MAXIMUM_STRINGS) */
static long split(char const *text, char const **pieces)
{
	long count = 0;

	while (text && count < MAXIMUM_STRINGS)
	{
		long length = (long)strcspn(text, "|");
		char *piece = allocate(length + 1);

		if (!piece)
			break;
		memcpy(piece, text, length);
		pieces[count++] = piece;
		if (!text[length])
			break;
		text += length + 1;
	}
	return count;
}

/* a spinner's strings, or its values, split: its own, but Video Setup's
sizes are the display's (sdl_platform.c), shown "1920 x 1080" and set
"1920x1080": its resolutions after Resolution's own (NATIVE), and the
window sizes that fit it in place of Window Size's own */
static long spinner_split(struct halo_menu_widget const *widget, boolean values, char const **pieces)
{
	long count = split(values ? widget->values : widget->strings, pieces);
	long widths[MAXIMUM_STRINGS], heights[MAXIMUM_STRINGS];
	long added, index;

	if (widget->setting && !strcmp(widget->setting, "display.resolution"))
		added = platform_display_resolutions(widths, heights, (int)(MAXIMUM_STRINGS - count));
	else if (widget->setting && !strcmp(widget->setting, "display.window_size"))
	{
		added = platform_window_sizes(widths, heights, MAXIMUM_STRINGS);
		if (added > 0)
			count = 0;
	}
	else if (widget->setting && !strcmp(widget->setting, "display.frame_rate"))
	{
		/* the Mac app's Frame Rate: the display's own highest rate
		(HALO_DISPLAY_MAX_FPS, port/ios/host/host_main.m) before the last
		choice, Unlimited, when it is none of those listed */
		const char *rate;
		long fps;
		char text[16];
		char *piece;

		if (pc_menu_display_rate_refresh() > 0)
		{
			if (!values && count > 0)
				pieces[0] = display_rate_label;
			return count;
		}
		rate = getenv("HALO_DISPLAY_MAX_FPS");
		fps = rate ? atol(rate) : 0;

		if (fps < 1 || fps > 1000 || count < 1 || count >= MAXIMUM_STRINGS)
			return count;
		snprintf(text, sizeof(text), "%ld", fps);
		/* (the values are the numbers themselves, so both lists are searched alike) */
		for (index = 0; index < count; index++)
		{
			if (!strcmp(pieces[index], text))
				return count;
		}
		piece = allocate((long)strlen(text) + 1);
		if (!piece)
			return count;
		strcpy(piece, text);
		pieces[count] = pieces[count - 1];
		pieces[count - 1] = piece;
		return count + 1;
	}
	else
		return count;
	for (index = 0; index < added; index++)
	{
		char text[32];
		char *piece;

		snprintf(text, sizeof(text), values ? "%ldx%ld" : "%ld x %ld", widths[index], heights[index]);
		piece = allocate((long)strlen(text) + 1);
		if (!piece)
			break;
		strcpy(piece, text);
		pieces[count++] = piece;
	}
	return count;
}

/* a frame drawn from one of our PNGs, at width by height: its D3D texture
is a small one, which the PNG is drawn for (the game draws a bitmap in units
of its size, to whatever texture it has); FALSE when the texture could not be
made */
static boolean png_frame_build(struct bitmap_data *bitmap, long tag_index, char const *png, long width, long height)
{
	struct bitmap_data **bitmaps;

	bitmap->signature = BITMAP_GROUP_TAG;
	bitmap->width = PLACEHOLDER_SIZE;
	bitmap->height = PLACEHOLDER_SIZE;
	bitmap->depth = 1;
	bitmap->type = _bitmap_type_2d;
	bitmap->format = _bitmap_format_a8r8g8b8;
	bitmap->flags = FLAG(_bitmap_has_power_of_two_dimensions_bit);
	bitmap->tag_index = tag_index;
	bitmap->cache_block_index = NONE;
	if (!rasterizer_bitmap_new(bitmap))
		return FALSE;
	bitmap->width = (short)width;
	bitmap->height = (short)height;
	bitmaps = realloc(menu_tags.bitmaps, (menu_tags.bitmap_count + 1) * sizeof(*menu_tags.bitmaps));
	if (!bitmaps)
	{
		rasterizer_bitmap_delete(bitmap);
		return FALSE;
	}
	menu_tags.bitmaps = bitmaps;
	menu_tags.bitmaps[menu_tags.bitmap_count++] = bitmap;
	/* (none without a renderer: debug.null_renderer) */
	if (bitmap->hardware_format)
		halo_menus_art_register(bitmap->hardware_format, png);
	return TRUE;
}

/* (a frame drawn at its own width and height, x and y into the widget: the texture stays
the bitmap's, drawn smaller or larger, ui_widget.c) */
static void frame_placement_add(struct bitmap_data *bitmap, struct halo_menu_frame const *data)
{
	struct menu_frame_placement *placements = realloc(menu_tags.placements,
		(menu_tags.placement_count + 1) * sizeof(*menu_tags.placements));

	if (placements)
	{
		menu_tags.placements = placements;
		placements[menu_tags.placement_count].bitmap = bitmap;
		placements[menu_tags.placement_count].x = (short)PIN(data->x, -2048, 2048);
		placements[menu_tags.placement_count].y = (short)PIN(data->y, -2048, 2048);
		placements[menu_tags.placement_count].width = (short)data->width;
		placements[menu_tags.placement_count].height = (short)data->height;
		menu_tags.placement_count++;
	}
}

static void *bitmap_build(struct halo_menu_bitmap const *source, long tag_index)
{
	struct bitmap_group *group = allocate(sizeof(struct bitmap_group));
	struct bitmap_group_sequence *sequence = allocate(sizeof(struct bitmap_group_sequence));
	struct bitmap_data *bitmaps = allocate(source->frame_count * sizeof(struct bitmap_data));
	long frame;

	if (build.failed)
		return group;
	if (!source->frame_count)
	{
		problem(source->file, source->line, "a bitmap has no frames:", source->name);
		return group;
	}
	sequence->first_bitmap_index = 0;
	sequence->bitmap_count = (short)source->frame_count;
	group->sequences.count = 1;
	group->sequences.address = sequence;
	group->bitmaps.count = source->frame_count;
	group->bitmaps.address = bitmaps;
	for (frame = 0; frame < source->frame_count; frame++)
	{
		struct halo_menu_frame const *data = &build.menus->frames[source->first_frame + frame];
		struct bitmap_data *bitmap = &bitmaps[frame];
		char const *png = data->png;
		char art[512];
		long width = data->width, height = data->height;

		/* (a frame of the map's: a copy of its bitmap, which the texture cache
		loads from the map as its own; in a game map that has not got it, its
		png where it has one, else nothing) */
		if (data->map && build.game_map && tag_loaded(BITMAP_GROUP_TAG, data->map) == NONE)
		{
			if (!png)
			{
				png = BLANK_PNG;
				width = height = PLACEHOLDER_SIZE;
			}
		}
		else if (data->map)
		{
			long group_index = map_tag(BITMAP_GROUP_TAG, data->map, source->file, source->line);
			struct bitmap_group *group_source;

			if (group_index == NONE)
				return group;
			group_source = bitmap_group_get(group_index);
			if (data->index < 0 || data->index >= group_source->bitmaps.count)
			{
				/* (the map's bitmap can have fewer frames than the PC art the
				file names, ui.map's arrows among them, and a game map's copy
				fewer than ui.map's: its png then, as when the map has not got it) */
				if (!png)
				{
					problem(source->file, source->line, "the map's bitmap has no such frame:", data->map);
					return group;
				}
				goto frame_png;
			}
			memcpy(bitmap, (struct bitmap_data *)group_source->bitmaps.address + data->index, sizeof(*bitmap));
			bitmap->cache_block_index = NONE;
			bitmap->base_address = NULL;
			/* (scaled to a size of the file's: the texture stays the map's,
			drawn smaller or larger, ui_widget.c) */
			if (data->width > 0 && data->height > 0 && data->width <= 2048 && data->height <= 2048)
				frame_placement_add(bitmap, data);
			/* (ui.map has the picture, which a game map's menus draw from the player's copy of it) */
			if (!build.game_map && extraction_count < MAXIMUM_EXTRACTIONS && frame_wants_save(data))
			{
				extractions[extraction_count].bitmap = bitmap;
				extractions[extraction_count].path = data->cache;
				extraction_count++;
			}
			continue;
		}

	frame_png:
		if (width <= 0 || height <= 0 || width > 2048 || height > 2048)
		{
			problem(source->file, source->line, "a frame is 1 to 2048 wide and high:", png);
			return group;
		}
		/* (a frame's cache, where it has one, is tried before its png: "cache|png") */
		if (data->cache && png)
		{
			/* a game map's frame whose picture is not saved at all (not merely stale) draws its png, the blank one
			for a picture: logged so a capture can fail on it (the capture tool: "the picture is not saved") */
			if (build.game_map && data->map && !halo_menus_cache_exists(data->cache))
				platform_log("menus: the picture " HOST_LOG_PRIVATE " is not saved, drawing " HOST_LOG_PRIVATE, data->cache, png);
			snprintf(art, sizeof(art), "%s|%s", data->cache, png);
			png = art;
		}
		if (!png_frame_build(bitmap, tag_index, png, width, height))
		{
			problem(source->file, source->line, "could not make the texture of bitmap", source->name);
			return group;
		}
		if (data->x || data->y)
			frame_placement_add(bitmap, data);
	}
	return group;
}

/* adds a conditional widget to the definition, if it has not got it */
static void conditional_add(struct ui_widget_definition *definition, long tag_index, long flags)
{
	struct ui_widget_conditional_reference *conditionals =
		(struct ui_widget_conditional_reference *)definition->conditional_widgets.address;
	struct ui_widget_conditional_reference *grown;
	long count = definition->conditional_widgets.count, index;

	for (index = 0; index < count; index++)
	{
		if (conditionals[index].widget_tag.index == tag_index)
			return;
	}
	grown = allocate((count + 1) * sizeof(*grown));
	if (!grown)
		return;
	/* (the game's memcpy asserts on a NULL source, even for nothing) */
	if (count)
		memcpy(grown, conditionals, count * sizeof(*grown));
	reference_set(&grown[count].widget_tag, UI_WIDGET_DEFINITION_TAG, tag_index);
	grown[count].flags = flags;
	definition->conditional_widgets.address = grown;
	definition->conditional_widgets.count = count + 1;
}

static void handler_build(struct ui_widget_event_handler_reference *handler, struct halo_menu_handler const *source,
	long event_type, struct ui_widget_definition *definition)
{
	char const *targets[5];
	long target_count = 0;

	handler->event_type = (short)event_type;
	reference_clear(&handler->widget_tag, UI_WIDGET_DEFINITION_TAG);
	reference_clear(&handler->sound_effect, SOUND_TAG);
	if (source->run)
	{
		handler->function = (short)function_index(source->run, source->file, source->line);
		SET_FLAG(handler->flags, _event_handler_run_function_bit, TRUE);
	}
	if (source->script)
	{
		strncpy(handler->script, source->script, sizeof(handler->script) - 1);
		SET_FLAG(handler->flags, _event_handler_run_scenario_script_bit, TRUE);
	}
	else if (source->label)
	{
		strncpy(handler->script, source->label, sizeof(handler->script) - 1);
	}
	if (source->open)
	{
		targets[target_count++] = source->open;
		SET_FLAG(handler->flags, _event_handler_open_widget_bit, TRUE);
	}
	if (source->replace)
	{
		targets[target_count++] = source->replace;
		SET_FLAG(handler->flags, _event_handler_replace_self_with_widget_bit, TRUE);
	}
	if (source->focus)
	{
		targets[target_count++] = source->focus;
		SET_FLAG(handler->flags, _event_handler_give_focus_to_widget_bit, TRUE);
	}
	if (source->back)
		SET_FLAG(handler->flags, _event_handler_go_back_to_previous_widget_bit, TRUE);
	if (source->branch)
		SET_FLAG(handler->flags, _event_handler_try_to_branch_on_failure_bit, TRUE);
	if (source->close)
	{
		if (!strcmp(source->close, "current"))
			SET_FLAG(handler->flags, _event_handler_close_current_widget_bit, TRUE);
		else if (!strcmp(source->close, "all"))
			SET_FLAG(handler->flags, _event_handler_close_all_widgets_bit, TRUE);
		else if (!strcmp(source->close, "other") && source->widget)
			SET_FLAG(handler->flags, _event_handler_close_other_widget_bit, TRUE);
		else
			problem(source->file, source->line, "close is \"current\", \"all\" or \"other\" (with widget=)",
				source->close);
	}
	if (source->reload)
	{
		if (!strcmp(source->reload, "self"))
			SET_FLAG(handler->flags, _event_handler_reload_self_bit, TRUE);
		else if (!strcmp(source->reload, "other") && source->widget)
			SET_FLAG(handler->flags, _event_handler_reload_other_widget_bit, TRUE);
		else
			problem(source->file, source->line, "reload is \"self\" or \"other\" (with widget=)", source->reload);
	}
	if (source->widget)
		targets[target_count++] = source->widget;
	if (target_count > 1)
	{
		long index;

		/* (several flags may share the one widget) */
		for (index = 1; index < target_count; index++)
		{
			if (strcmp(targets[index], targets[0]))
				problem(source->file, source->line, "a handler names one widget (open, replace, focus or widget)",
					NULL);
		}
	}
	if (target_count)
	{
		reference_set(&handler->widget_tag, UI_WIDGET_DEFINITION_TAG,
			tag_named(UI_WIDGET_DEFINITION_TAG, targets[0], source->file, source->line));
	}
	if (source->sound)
		reference_set(&handler->sound_effect, SOUND_TAG, map_tag(SOUND_TAG, source->sound, source->file, source->line));
	if (source->otherwise)
	{
		if (!source->run)
			problem(source->file, source->line, "otherwise needs run (the function whose failure it is for)", NULL);
		SET_FLAG(handler->flags, _event_handler_try_to_branch_on_failure_bit, TRUE);
		conditional_add(definition, tag_named(UI_WIDGET_DEFINITION_TAG, source->otherwise, source->file, source->line), 1);
	}
}

static void setting_add(struct halo_menu_widget const *source, long definition_index)
{
	struct pc_menu_setting *setting;

	menu_tags.settings = realloc(menu_tags.settings, (menu_tags.setting_count + 1) * sizeof(*menu_tags.settings));
	setting = &menu_tags.settings[menu_tags.setting_count++];
	memset(setting, 0, sizeof(*setting));
	setting->definition_index = definition_index;
	setting->setting = source->setting;
	setting->loaded_index = NONE;
	setting->value_count = spinner_split(source, TRUE, setting->values);
}

/* a font: large, small, terminal, or the map's by its path */
static long font_tag(char const *font, char const *file, long line)
{
	char const *path = !strcmp(font, "large") ? "ui\\large_ui" :
		!strcmp(font, "small") ? "ui\\small_ui" :
		!strcmp(font, "terminal") ? "ui\\interstate" : font;

	return map_tag(FONT_TAG, path, file, line);
}

/* a settings list's rows (its op_ children) packed from row_top at
row_pitch, in the order of the y the file gives them: a row for another
platform is never read, so the rows after it move up into its place; rows
the file gives one y (one of them shown at a time) keep sharing it */
static void rows_pack(struct halo_menu_widget const *source, struct ui_widget_child_reference *children, long count)
{
	long placed = 0, slot = -1;
	short previous = 0;

	if (source->type == NULL || strcmp(source->type, "column_list") || source->row_pitch < 1)
	{
		problem(source->file, source->line, "row_pitch is for a column list:", source->name);
		return;
	}
	while (placed < count)
	{
		long child, lowest = NONE;

		/* (the next row by its y as written; children are few) */
		for (child = 0; child < count; child++)
		{
			if (strncmp(children[child].name, "op_", 3) || children[child].flags & 0x80000000UL)
				continue;
			if (lowest == NONE || children[child].vertical_offset < children[lowest].vertical_offset)
				lowest = child;
		}
		if (lowest == NONE)
			break;
		if (slot < 0 || children[lowest].vertical_offset != previous)
			slot++;
		previous = children[lowest].vertical_offset;
		/* (marked while packing, so it is not taken again) */
		children[lowest].flags |= 0x80000000UL;
		children[lowest].vertical_offset = (short)(source->row_top + slot * source->row_pitch);
		placed++;
	}
	for (placed = 0; placed < count; placed++)
		children[placed].flags &= ~0x80000000UL;
}

/* the record of a tag to write to, made if the tag has none (NULL: out of memory, and the tag stays unsaid) */
static struct halo_menu_meta *meta_note(long tag_index)
{
	struct halo_menu_meta *grown;
	long index;

	for (index = 0; index < menu_tags.meta_count; index++)
	{
		if (menu_tags.meta[index].tag_index == tag_index)
			return &menu_tags.meta[index];
	}
	grown = realloc(menu_tags.meta, (menu_tags.meta_count + 1) * sizeof(*grown));
	if (!grown)
		return NULL;
	menu_tags.meta = grown;
	memset(&grown[menu_tags.meta_count], 0, sizeof(*grown));
	grown[menu_tags.meta_count].tag_index = tag_index;
	grown[menu_tags.meta_count].title_strings = NONE;
	grown[menu_tags.meta_count].chip_row = NONE;
	return &grown[menu_tags.meta_count++];
}

/* the menus' <title>s: each widget noted as its screen's title, with its text (a widget of the map's that this map
does not have, a disc screen's title while a game map is loaded, is left alone) */
static void titles_note(void)
{
	struct halo_menus const *menus = build.menus;
	long index;

	for (index = 0; index < menus->title_count && !build.failed; index++)
	{
		struct halo_menu_title const *title = &menus->titles[index];
		long widget = strchr(title->widget, '\\') ? tag_loaded(UI_WIDGET_DEFINITION_TAG, title->widget) :
			tag_named(UI_WIDGET_DEFINITION_TAG, title->widget, title->file, title->line);
		long strings = tag_named(UNICODE_STRING_LIST_TAG, title->strings, title->file, title->line);
		struct halo_menu_meta *meta;

		if (widget == NONE || strings == NONE)
			continue;
		meta = meta_note(widget);
		if (meta)
		{
			meta->role = HALO_MENU_ROLE_TITLE;
			meta->title_strings = strings;
		}
	}
}

/* the menus' <back>s: each screen noted as one whose back action does not go to another menu screen (a screen of
the map's that this map does not have is left alone, as the titles' are) */
static void backs_note(struct halo_menus const *menus, boolean own_screens)
{
	long index;

	for (index = 0; index < menus->back_count; index++)
	{
		struct halo_menu_back_screen const *back = &menus->backs[index];
		boolean disc = strchr(back->screen, '\\') != NULL;
		long screen;
		struct halo_menu_meta *meta;

		/* (a screen of ours exists only in a map whose menus were built) */
		if (!disc && !own_screens)
			continue;
		screen = disc ? tag_loaded(UI_WIDGET_DEFINITION_TAG, back->screen) :
			tag_named(UI_WIDGET_DEFINITION_TAG, back->screen, back->file, back->line);
		if (screen == NONE)
			continue;
		meta = meta_note(screen);
		if (meta)
			meta->back = back->scope;
	}
}

/* a map whose menus are not built (a campaign map: no multiplayer collection, so no pause patch) still has the
screens the menus' files declare a back for, and the disc's own pause menu is one: its scope is declared data, so it is
noted whether or not the menus were built (menu_tags_loaded), never left at the default */
static void backs_note_only(void)
{
	struct halo_menus const *menus = halo_menus_load();

	if (menus)
		backs_note(menus, FALSE);
}

/* a widget noted as a standard tall row */
static void row_tall_note(long tag_index)
{
	struct halo_menu_meta *meta = tag_index == NONE ? NULL : meta_note(tag_index);

	if (meta)
	{
		meta->role = HALO_MENU_ROLE_ROW;
		meta->tall = TRUE;
	}
}

static void *widget_build(long widget_index)
{
	struct halo_menus const *menus = build.menus;
	struct halo_menu_widget const *source = &menus->widgets[widget_index];
	struct ui_widget_definition *definition = allocate(sizeof(struct ui_widget_definition));
	char const *leaf = strrchr(source->name, '/') ? strrchr(source->name, '/') + 1 : source->name;
	long child, handler, input, conditional, replace, count;

	if (!definition)
		return NULL;
	strncpy(definition->name, leaf, sizeof(definition->name) - 1);
	definition->type = _widget_type_container;
	if (source->type)
	{
		long type = name_index(source->type, widget_type_names, NUMBEROF(widget_type_names));

		if (type == NONE)
			problem(source->file, source->line, "there is no widget type", source->type);
		else
			definition->type = (short)type;
	}
	definition->controller_index = 4;
	if (source->controller && strcmp(source->controller, "any"))
	{
		if (strlen(source->controller) != 1 || source->controller[0] < '1' || source->controller[0] > '4')
			problem(source->file, source->line, "controller is 1 to 4, or \"any\":", source->controller);
		else
			definition->controller_index = (short)(source->controller[0] - '1');
	}
	definition->bounds.y0 = (short)source->top;
	definition->bounds.x0 = (short)source->left;
	definition->bounds.y1 = (short)(source->top + (source->has_height ? source->height : 480));
	definition->bounds.x1 = (short)(source->left + (source->has_width ? source->width : 640));
	definition->flags = flags_parse(source->flags, widget_flag_names, NUMBEROF(widget_flag_names),
		source->file, source->line);
	/* (in a network game the clock runs on) */
	if (build.game_map)
		definition->flags &= ~FLAG(1); /* pause_game */
	definition->milliseconds_to_auto_close = source->auto_close;
	definition->auto_close_fade_time = source->auto_close_fade;
	reference_clear(&definition->background_bitmap, BITMAP_GROUP_TAG);
	if (source->bitmap)
	{
		reference_set(&definition->background_bitmap, BITMAP_GROUP_TAG,
			tag_named(BITMAP_GROUP_TAG, source->bitmap, source->file, source->line));
	}
	/* the game data inputs */
	for (count = 0, input = source->first_input; input != HALO_MENU_NONE; input = menus->inputs[input].next)
		count++;
	if (count)
	{
		struct ui_widget_game_data_input_reference *inputs = allocate(count * sizeof(*inputs));

		definition->game_data_inputs.count = count;
		definition->game_data_inputs.address = inputs;
		for (count = 0, input = source->first_input; inputs && input != HALO_MENU_NONE; input = menus->inputs[input].next)
		{
			struct halo_menu_input const *data = &menus->inputs[input];

			inputs[count++].function = (short)game_data_input_index(data->input, data->file, data->line);
		}
	}
	/* search and replace */
	for (count = 0, replace = source->first_replace; replace != HALO_MENU_NONE; replace = menus->replaces[replace].next)
		count++;
	if (count)
	{
		struct ui_widget_search_and_replace_reference *replaces = allocate(count * sizeof(*replaces));

		definition->search_and_replace_functions.count = count;
		definition->search_and_replace_functions.address = replaces;
		for (count = 0, replace = source->first_replace; replaces && replace != HALO_MENU_NONE;
			replace = menus->replaces[replace].next)
		{
			struct halo_menu_replace const *item = &menus->replaces[replace];
			long function = item->function ? name_index(item->function, replace_names, NUMBEROF(replace_names)) : 0;

			if (function == NONE)
				problem(item->file, item->line, "a replace function is none or controller:", item->function);
			strncpy(replaces[count].search_string, item->search, sizeof(replaces[count].search_string) - 1);
			/* (the PC version's own are none here) */
			replaces[count++].replace_function = (short)(function == 1 ? 1 : 0);
		}
	}
	/* the text */
	reference_clear(&definition->text_label_string_list, UNICODE_STRING_LIST_TAG);
	reference_clear(&definition->text_font, FONT_TAG);
	if ((source->text != NULL) + (source->strings != NULL) + (source->string_list != NULL) > 1)
		problem(source->file, source->line, "a widget has one of text, strings and string_list:", source->name);
	if (build.text_tags[widget_index] != NONE)
	{
		reference_set(&definition->text_label_string_list, UNICODE_STRING_LIST_TAG, build.text_tags[widget_index]);
	}
	else if (build.spinner_tags[widget_index] != NONE)
	{
		reference_set(&definition->text_label_string_list, UNICODE_STRING_LIST_TAG, build.spinner_tags[widget_index]);
		/* (a spinner's items; a text of a setting shows the one string its index names) */
		if (definition->type == _widget_type_spinner_list)
			definition->list_flags |= FLAG(_list_items_generated_from_string_list_tag_bit);
	}
	else if (source->string_list)
	{
		reference_set(&definition->text_label_string_list, UNICODE_STRING_LIST_TAG,
			tag_named(UNICODE_STRING_LIST_TAG, source->string_list, source->file, source->line));
	}
	definition->string_list_index = (short)source->string_index;
	/* (our own text is white in the large font, unless given) */
	if (source->text || source->strings)
	{
		definition->text_color.alpha = definition->text_color.red = 1.0f;
		definition->text_color.green = definition->text_color.blue = 1.0f;
		if (!source->font)
			reference_set(&definition->text_font, FONT_TAG, font_tag("large", source->file, source->line));
	}
	if (source->color && !parse_color(source->color, &definition->text_color))
		problem(source->file, source->line, "a color is #RRGGBB or #AARRGGBB:", source->color);
	if (source->font)
		reference_set(&definition->text_font, FONT_TAG, font_tag(source->font, source->file, source->line));
	if (source->align)
	{
		long align = name_index(source->align, align_names, NUMBEROF(align_names));

		if (align == NONE)
			problem(source->file, source->line, "align is \"left\", \"right\" or \"center\":", source->align);
		else
			definition->justification = (short)align;
	}
	definition->text_box_flags = (word)flags_parse(source->text_flags, text_flag_names, NUMBEROF(text_flag_names),
		source->file, source->line);
	definition->horizontal_offset = (short)source->text_x;
	definition->vertical_offset = (short)source->text_y;
	if (source->text_scale != -1 && (source->text_scale < 1 || source->text_scale > 100))
		problem(source->file, source->line, "text_scale is a percent from 1 to 100:", "out of range");
	definition->text_scale_percent = (short)(source->text_scale == 100 || source->text_scale < 0 || source->text_scale > 100 ? 0 : source->text_scale);
	/* the list */
	definition->list_flags |= flags_parse(source->list_flags, list_flag_names, NUMBEROF(list_flag_names),
		source->file, source->line);
	/* (strings are a spinner's, or the state word of a row that opens a screen: a text of a setting) */
	if (source->strings && (!(definition->type == _widget_type_spinner_list ||
		(definition->type == _widget_type_text_box && source->setting)) || source->first_child != HALO_MENU_NONE))
		problem(source->file, source->line, "strings are for a spinner, or a text of a setting, with no children:",
			source->name);
	if (TEST_FLAG(definition->list_flags, _list_items_generated_from_string_list_tag_bit) &&
		(definition->type != _widget_type_spinner_list || source->first_child != HALO_MENU_NONE ||
			definition->text_label_string_list.index == NONE))
		problem(source->file, source->line, "items_from_strings is for a spinner with strings and no children:",
			source->name);
	if (source->setting)
	{
		if (!source->strings || !source->values)
			problem(source->file, source->line, "a setting needs strings and values:", source->name);
		else
			setting_add(source, build.widget_tags[widget_index]);
	}
	if (source->row)
	{
		if (strcmp(source->row, "tall"))
			problem(source->file, source->line, "row is tall, or not given:", source->name);
		else
			row_tall_note(build.widget_tags[widget_index]);
	}
	if (source->bar_slot)
	{
		/* a glyph or caption of a screen's bar (menu_files.c, read_action) */
		struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

		if (meta)
		{
			meta->role = HALO_MENU_ROLE_BAR_ACTION;
			meta->slot = (unsigned char)source->bar_slot;
			meta->scope = (unsigned char)source->bar_scope;
			meta->typing = (unsigned char)source->bar_typing;
		}
	}
	if (source->visible_rows)
	{
		if (definition->type != _widget_type_column_list || source->visible_rows < 1 || source->visible_rows > 64)
			problem(source->file, source->line, "visible_rows is 1 to 64, for a column list:", source->name);
		else
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
				meta->visible_rows = (short)source->visible_rows;
		}
	}
	if (source->strip)
	{
		if (strcmp(source->strip, "fade"))
			problem(source->file, source->line, "strip is fade, or not given:", source->name);
		else
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
				meta->strip = TRUE;
		}
	}
	if (source->chip_row)
	{
		/* a chip row: a column list whose left and right step its members (left_right_tabs_items, which the
		generator writes with it) and whose Down leaves to the widget named */
		long target = tag_named(UI_WIDGET_DEFINITION_TAG, source->chip_row, source->file, source->line);

		if (definition->type != _widget_type_column_list)
			problem(source->file, source->line, "a chip row is a column list:", source->name);
		else if (target != NONE)
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
				meta->chip_row = target;
		}
	}
	if (source->chip)
	{
		int group = !strncmp(source->chip, "tab ", 4) && source->chip[4] >= '0' && source->chip[4] < '0' + HALO_UI_CHIP_GROUPS &&
			!source->chip[5] ? source->chip[4] - '0' : -1;

		if (group >= 0 || !strcmp(source->chip, "action"))
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
			{
				meta->chip = (unsigned char)(group < 0 ? HALO_MENU_CHIP_ACTION : HALO_MENU_CHIP_TAB);
				meta->chip_group = (unsigned char)(group < 0 ? 0 : group);
			}
		}
		else
			problem(source->file, source->line, "chip is \"tab N\" (N below HALO_UI_CHIP_GROUPS) or \"action\":", source->name);
	}
	if (source->chip_part)
	{
		static char const *const parts[] = { NULL, "caption", "caption_selected", "alone", "alone_selected", "count_box",
			"value", "value_selected" };
		int part;

		for (part = HALO_MENU_CHIP_PART_VALUE_SELECTED; part > HALO_MENU_CHIP_PART_NONE; part--)
			if (!strcmp(source->chip_part, parts[part]))
				break;
		if (part == HALO_MENU_CHIP_PART_NONE)
			problem(source->file, source->line, "chip_part is a part of a counted chip (caption, ..., value_selected):",
				source->name);
		else
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
				meta->chip_part = (unsigned char)part;
		}
	}
	if (source->map_tile)
	{
		/* a map strip's tile ("narrow N", "wide N") or its shape's focus outline ("narrow focus", "wide focus") */
		char const *rest = !strncmp(source->map_tile, "narrow ", 7) ? source->map_tile + 7 :
			!strncmp(source->map_tile, "wide ", 5) ? source->map_tile + 5 : NULL;
		char *end = NULL;
		long slot = rest && !strcmp(rest, "focus") ? HALO_MENU_MAP_TILE_FOCUS : rest ? strtol(rest, &end, 10) : -1;

		if (!rest || (slot != HALO_MENU_MAP_TILE_FOCUS && (end == rest || *end || slot < 0 || slot >= HALO_MENU_MAP_TILE_FOCUS)))
			problem(source->file, source->line, "map_tile is \"narrow N\", \"wide N\", \"narrow focus\" or \"wide focus\":",
				source->name);
		else
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
			{
				meta->map_tile = (unsigned char)(source->map_tile[0] == 'n' ? HALO_MENU_MAP_TILE_NARROW : HALO_MENU_MAP_TILE_WIDE);
				meta->map_tile_slot = (unsigned char)slot;
			}
		}
	}
	if (source->panel)
	{
		if (strcmp(source->panel, "detail"))
			problem(source->file, source->line, "panel is detail, or not given:", source->name);
		else
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
				meta->panel = HALO_MENU_PANEL_DETAIL;
		}
	}
	if (source->edits_profile)
	{
		if (strcmp(source->edits_profile, "true"))
			problem(source->file, source->line, "edits_profile is true, or not given:", source->name);
		else
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
				meta->edits_profile = TRUE;
		}
	}
	if (source->focus)
	{
		if (definition->type != _widget_type_column_list || (strcmp(source->focus, "entry") && strcmp(source->focus, "card")))
			problem(source->file, source->line, "focus is entry or card, for a column list, or not given:", source->name);
		else
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
				meta->focus = strcmp(source->focus, "card") ? HALO_MENU_FOCUS_ENTRY : HALO_MENU_FOCUS_CARD;
		}
	}
	if (source->picture_width || source->picture_height)
	{
		if (source->picture_width < 1 || source->picture_height < 1 || source->picture_width > 4096 ||
			source->picture_height > 4096 || !source->bitmap)
			problem(source->file, source->line, "picture_width and picture_height are both 1 to 4096, for a widget with a bitmap:", source->name);
		else
		{
			struct halo_menu_meta *meta = meta_note(build.widget_tags[widget_index]);

			if (meta)
			{
				meta->picture_width = (short)source->picture_width;
				meta->picture_height = (short)source->picture_height;
			}
		}
	}
	reference_clear(&definition->list_header_bitmap, BITMAP_GROUP_TAG);
	reference_clear(&definition->list_footer_bitmap, BITMAP_GROUP_TAG);
	if (source->header_bitmap)
	{
		reference_set(&definition->list_header_bitmap, BITMAP_GROUP_TAG,
			tag_named(BITMAP_GROUP_TAG, source->header_bitmap, source->file, source->line));
	}
	if (source->footer_bitmap)
	{
		reference_set(&definition->list_footer_bitmap, BITMAP_GROUP_TAG,
			tag_named(BITMAP_GROUP_TAG, source->footer_bitmap, source->file, source->line));
	}
	parse_bounds(source->header_bounds, &definition->list_header_bounds, source->file, source->line);
	parse_bounds(source->footer_bounds, &definition->list_footer_bounds, source->file, source->line);
	reference_clear(&definition->extended_description_widget, UI_WIDGET_DEFINITION_TAG);
	if (source->description)
	{
		if (definition->type != _widget_type_column_list)
			problem(source->file, source->line, "a description is for a column list:", source->name);
		reference_set(&definition->extended_description_widget, UI_WIDGET_DEFINITION_TAG,
			tag_named(UI_WIDGET_DEFINITION_TAG, source->description, source->file, source->line));
	}
	/* the children */
	for (count = 0, child = source->first_child; child != HALO_MENU_NONE; child = menus->children[child].next)
		count++;
	if (definition->type == _widget_type_spinner_list && count != 0 && count != 1 && count != 3)
		problem(source->file, source->line, "a spinner has 0, 1 or 3 children:", source->name);
	if (count)
	{
		struct ui_widget_child_reference *children = allocate(count * sizeof(*children));

		definition->child_widgets.count = count;
		definition->child_widgets.address = children;
		for (count = 0, child = source->first_child; children && child != HALO_MENU_NONE; child = menus->children[child].next)
		{
			struct halo_menu_child const *entry = &menus->children[child];
			long tag_index = entry->nested != HALO_MENU_NONE ? build.widget_tags[entry->nested] :
				tag_named(UI_WIDGET_DEFINITION_TAG, entry->widget, entry->file, entry->line);
			char const *name = entry->nested != HALO_MENU_NONE ? menus->widgets[entry->nested].name : entry->widget;
			char const *child_leaf = strrchr(name, '/') ? strrchr(name, '/') + 1 : name;

			reference_set(&children[count].widget_tag, UI_WIDGET_DEFINITION_TAG, tag_index);
			strncpy(children[count].name, child_leaf, sizeof(children[count].name) - 1);
			children[count].horizontal_offset = (short)entry->x;
			children[count].vertical_offset = (short)entry->y;
			if (entry->controller)
			{
				if (strlen(entry->controller) != 1 || entry->controller[0] < '1' || entry->controller[0] > '4')
					problem(entry->file, entry->line, "a child's controller is 1 to 4:", entry->controller);
				SET_FLAG(children[count].flags, _child_widget_use_custom_controller_index_bit, TRUE);
				children[count].custom_controller_index = (short)(entry->controller[0] - '1');
			}
			/* (the conditions the row waits on: the reader took only the words menu_live_rows.h has) */
			if (entry->shown_when)
				children[count].flags |= (long)menu_shown_when_flag(entry->shown_when);
			if (entry->disabled_when)
				children[count].flags |= (long)menu_disabled_when_flag(entry->disabled_when);
			count++;
		}
		if (children && source->row_pitch)
			rows_pack(source, children, count);
	}
	/* the conditional widgets */
	for (conditional = source->first_conditional; conditional != HALO_MENU_NONE;
		conditional = menus->conditionals[conditional].next)
	{
		struct halo_menu_conditional const *item = &menus->conditionals[conditional];

		conditional_add(definition, tag_named(UI_WIDGET_DEFINITION_TAG, item->widget, item->file, item->line),
			item->if_failed ? 1 : 0);
	}
	/* the event handlers: one for each of each <on>'s events */
	for (count = 0, handler = source->first_handler; handler != HALO_MENU_NONE; handler = menus->handlers[handler].next)
		count++;
	if (count)
	{
		long total = 0;

		/* (count the events) */
		for (handler = source->first_handler; handler != HALO_MENU_NONE; handler = menus->handlers[handler].next)
		{
			char const *text = menus->handlers[handler].event;

			while (text && *text)
			{
				long length;

				text += strspn(text, " \t\r\n");
				length = (long)strcspn(text, " \t\r\n");
				if (!length)
					break;
				total++;
				text += length;
			}
		}
		if (total)
		{
			struct ui_widget_event_handler_reference *handlers = allocate(total * sizeof(*handlers));

			definition->event_handlers.count = total;
			definition->event_handlers.address = handlers;
			for (count = 0, handler = source->first_handler; handlers && handler != HALO_MENU_NONE;
				handler = menus->handlers[handler].next)
			{
				struct halo_menu_handler const *on = &menus->handlers[handler];
				char const *text = on->event;

				while (text && *text)
				{
					char word[64];
					long length, event;

					text += strspn(text, " \t\r\n");
					length = (long)strcspn(text, " \t\r\n");
					if (!length)
						break;
					if (length >= (long)sizeof(word))
						length = sizeof(word) - 1;
					memcpy(word, text, length);
					word[length] = 0;
					text += strcspn(text, " \t\r\n");
					event = name_index(word, event_names, NUMBEROF(event_names));
					if (event == NONE)
						problem(on->file, on->line, "there is no event", word);
					handler_build(&handlers[count++], on, event, definition);
				}
			}
		}
	}
	return definition;
}

/* the tag table with count more entries, the existing ones as they are */
static struct cache_file_tag_instance *instances_grow(long count, long *first_index, long *first_salt)
{
	long existing, index, salt = 0;
	struct cache_file_tag_instance *instances = cache_files_tag_instances(&existing);
	struct cache_file_tag_instance *grown;

	if (!instances)
		return NULL;
	/* (every tag's absolute index fits a tag index's 16 bits, short of
	NONE's, and the table's size cannot wrap: the map's count was checked
	as it loaded, cache_files.c, and is again) */
	if (existing < 0 || count < 0 || existing > UNSIGNED_SHORT_MAX - count)
	{
		platform_log("menus: %ld tags and the map's %ld are too many for a tag table", count, existing);
		return NULL;
	}
	grown = allocate((existing + count) * sizeof(*grown));
	if (!grown)
		return NULL;
	memcpy(grown, instances, existing * sizeof(*grown));
	for (index = 0; index < existing; index++)
	{
		long instance_salt = (unsigned long)instances[index].tag_index >> 16;

		if (instance_salt > salt)
			salt = instance_salt;
	}
	menu_tags.original_instances = instances;
	menu_tags.original_count = existing;
	*first_index = existing;
	*first_salt = salt + 1;
	return grown;
}

/* the next of the tags counted for the table (build.total), or NONE past
them, which would be written past the table */
static long next_tag(void)
{
	long tag_index;

	if (build.next >= build.total)
	{
		platform_log("menus: a tag past the %ld counted for the table", build.total);
		return NONE;
	}
	tag_index = ((build.first_salt + build.next) << 16) | (build.first_index + build.next);
	build.next++;
	return tag_index;
}

static void instance_set(struct cache_file_tag_instance *instances, long group_tag, long tag_index, char const *name,
	char const *suffix, void *definition)
{
	struct cache_file_tag_instance *instance;
	char *copy;

	if (tag_index == NONE)
		return;
	instance = &instances[DATUM_INDEX_TO_ABSOLUTE_INDEX(tag_index)];
	copy = allocate((long)strlen(PC_MENU_TAG_PREFIX) + (long)strlen(name) + (long)strlen(suffix) + 1);
	if (copy)
	{
		char *character;

		strcpy(copy, PC_MENU_TAG_PREFIX);
		strcat(copy, name);
		strcat(copy, suffix);
		/* (named as the map's tags are) */
		for (character = copy; *character; character++)
		{
			if (*character == '/')
				*character = '\\';
		}
	}
	instance->group_tag = group_tag;
	instance->parent_group_tags[0] = NONE;
	instance->parent_group_tags[1] = NONE;
	instance->tag_index = tag_index;
	/* (the name is read by tag_loaded: of none, when the copy failed, which
	fails the build) */
	instance->name = copy ? copy : "";
	instance->base_address = definition;
}

static void menu_tags_release(void)
{
	long index;

	extraction_count = 0;
	menu_pictures_pending = FALSE;
	halo_menus_pictures_forget();

	for (index = 0; index < menu_tags.bitmap_count; index++)
	{
		if (menu_tags.bitmaps[index]->hardware_format)
			rasterizer_bitmap_delete(menu_tags.bitmaps[index]);
	}
	halo_menus_art_forget();
	if (menu_tags.original_instances)
		cache_files_set_tag_instances(menu_tags.original_instances, menu_tags.original_count);
	/* (the game's free takes no NULL: settings is, with no setting spinners) */
	for (index = 0; index < menu_tags.block_count; index++)
		free(menu_tags.blocks[index]);
	if (menu_tags.blocks)
		free(menu_tags.blocks);
	if (menu_tags.bitmaps)
		free(menu_tags.bitmaps);
	if (menu_tags.placements)
		free(menu_tags.placements);
	if (menu_tags.settings)
		free(menu_tags.settings);
	if (menu_tags.patch_indices)
		free(menu_tags.patch_indices);
	if (menu_tags.meta)
		free(menu_tags.meta);
	memset(&menu_tags, 0, sizeof(menu_tags));
}

/* ---------- public code */

/* ---------- the in-game pause menu (a multiplayer map's)

Its list (RESUME GAME, LEAVE GAME; a custom map's own buttons too) gets
SETTINGS, the menus' settings (as the main menu's SETTINGS opens them), and
for the host END GAME, which ends the game as its time limit would: its
players stay, and the host picks the next map after the carnage report.
They are copies of the map's LEAVE GAME button (its look), put before it.
The map's pause screens move to fit them: on the Xbox's own (its box of
pausebox2 pieces), the box is the port's taller one (pause/pausebox_*:
tools/port_settings.py), centred where the old one was; on a custom map's,
what is below the list moves down. */

/* the screen SETTINGS opens: the settings hub (a game map has not got ui.map's screens) */
#define PAUSE_SETTINGS_SCREEN "xbox/settings/settings_screen"
#define PAUSE_BUTTON_SPACING 35
/* the Xbox look's comfortable row (xbox/settings.xml's hub rows): 36 units
drawn on a 39 pitch, in a 232 wide list (the pause row picture: a band closed at both ends) */
#define PAUSE_ROW_PITCH 39
#define PAUSE_ROW_WIDTH 232
#define PAUSE_ROW_BITMAP "pause/pause_row"
#define PAUSE_ROW_WIDEN (PAUSE_ROW_WIDTH - 202)
#define PAUSE_BOX_FIRST_BUTTONS 3
/* (the Xbox look's box: its rows raised into the stock box's tall top margin
and its legend raised with them, so the touch legend's 60 unit pills fit
between the last row and the box's bottom edge) */
#define PAUSE_LIST_RAISE 22
#define PAUSE_LEGEND_RAISE 15

static long ui_function_named(char const *name)
{
	long index;

	for (index = 0; index < 512; index++)
	{
		char const *function = ui_widget_event_handler_function_name(index);

		if (!function)
			break;
		if (!strcmp(function, name))
			return index;
	}
	return NONE;
}

static boolean tag_name_ends(long tag_index, char const *end)
{
	char const *name = tag_index == NONE ? NULL : tag_get_name(tag_index);
	size_t length = name ? strlen(name) : 0, end_length = strlen(end);

	return name && length >= end_length && !strcmp(name + length - end_length, end);
}

/* the index of the list's button that runs the function (LEAVE GAME's),
else NONE */
static long pause_quit_button(struct ui_widget_definition const *list, long quit_function)
{
	struct ui_widget_child_reference const *children = list->child_widgets.address;
	long child;

	for (child = 0; child < list->child_widgets.count; child++)
	{
		struct ui_widget_definition const *button;
		struct ui_widget_event_handler_reference const *handlers;
		long handler;

		if (children[child].widget_tag.index == NONE)
			continue;
		button = tag_get(UI_WIDGET_DEFINITION_TAG, children[child].widget_tag.index);
		handlers = button->event_handlers.address;
		for (handler = 0; handler < button->event_handlers.count; handler++)
		{
			if (handlers[handler].function == quit_function &&
				TEST_FLAG(handlers[handler].flags, _event_handler_run_function_bit))
			{
				return child;
			}
		}
	}
	return NONE;
}

/* a pause button drawn as the Xbox look's comfortable row: its picture, its
bounds (the tap band is the whole 39) and the hub rows' text place */
static boolean pause_row_style(struct ui_widget_definition *button)
{
	long bitmap = find(PAUSE_ROW_BITMAP, build.menus->bitmap_count, bitmap_name);

	if (bitmap == NONE)
		return FALSE;
	reference_set(&button->background_bitmap, BITMAP_GROUP_TAG, build.bitmap_tags[bitmap]);
	button->bounds.x1 = (short)(button->bounds.x0 + PAUSE_ROW_WIDTH);
	button->bounds.y1 = (short)(button->bounds.y0 + PAUSE_ROW_PITCH);
	button->justification = 2;
	button->horizontal_offset = 0;
	button->vertical_offset = 8;
	return TRUE;
}

/* a button like the model (its look), its own text, each of the model's
events (its A and Start) running the function and opening the widget (if
not NONE) */
static void *pause_button(struct cache_file_tag_instance *instances, struct ui_widget_definition const *model,
	char const *name, char const *text, long function, long widget_tag)
{
	struct ui_widget_definition *button = allocate(sizeof(*button));
	struct ui_widget_event_handler_reference *handlers =
		allocate(model->event_handlers.count * sizeof(struct ui_widget_event_handler_reference));
	long text_tag = next_tag(), handler;

	if (!button || !handlers || text_tag == NONE)
		return NULL;
	memcpy(button, model, sizeof(*button));
	instance_set(instances, UNICODE_STRING_LIST_TAG, text_tag, name, " text", string_list_build(&text, 1));
	reference_set(&button->text_label_string_list, UNICODE_STRING_LIST_TAG, text_tag);
	button->string_list_index = 0;
	button->game_data_inputs.count = 0;
	button->game_data_inputs.address = NULL;
	/* (the game's memcpy asserts on a NULL source, even for nothing) */
	if (model->event_handlers.count)
		memcpy(handlers, model->event_handlers.address, model->event_handlers.count * sizeof(*handlers));
	for (handler = 0; handler < model->event_handlers.count; handler++)
	{
		handlers[handler].flags = FLAG(_event_handler_run_function_bit);
		handlers[handler].function = (short)function;
		handlers[handler].script[0] = 0;
		reference_set(&handlers[handler].widget_tag, UI_WIDGET_DEFINITION_TAG, widget_tag);
		if (widget_tag != NONE)
		{
			handlers[handler].flags |= FLAG(_event_handler_open_widget_bit) |
				FLAG(_event_handler_try_to_branch_on_failure_bit);
		}
	}
	button->event_handlers.address = handlers;
	pause_row_style(button);
	return button;
}

/* the list's buttons: SETTINGS (and the host's END GAME) put before LEAVE
GAME (quit); returns how many were added */
static short pause_list_growth, pause_widen;

static long pause_list_patch(struct cache_file_tag_instance *instances, struct ui_widget_definition *list, long quit,
	boolean host)
{
	struct ui_widget_child_reference *children = list->child_widgets.address;
	long count = list->child_widgets.count, added = host ? 2 : 1, child;
	struct ui_widget_child_reference *grown = allocate((count + added) * sizeof(struct ui_widget_child_reference));
	struct ui_widget_definition const *model = tag_get(UI_WIDGET_DEFINITION_TAG, children[quit].widget_tag.index);
	long settings_widget = widget_named(PAUSE_SETTINGS_SCREEN);
	short spacing = count >= 2 ? (short)(children[count - 1].vertical_offset - children[count - 2].vertical_offset) :
		PAUSE_BUTTON_SPACING;
	void *buttons[2];
	long tags[2];

	if (!grown || settings_widget == NONE || spacing <= 0)
		return 0;
	tags[0] = next_tag();
	buttons[0] = pause_button(instances, model, "pause/settings_button", "SETTINGS",
		function_index("profile set edit begin", "pause", 0), build.widget_tags[settings_widget]);
	tags[1] = host ? next_tag() : NONE;
	buttons[1] = host ? pause_button(instances, model, "pause/end_game_button", "END GAME",
		function_index("port pause end game", "pause", 0), NONE) : NULL;
	if (tags[0] == NONE || !buttons[0] || (host && (tags[1] == NONE || !buttons[1])))
		return 0;
	for (child = 0; child < added; child++)
	{
		instance_set(instances, UI_WIDGET_DEFINITION_TAG, tags[child],
			child ? "pause/end_game_button" : "pause/settings_button", "", buttons[child]);
	}
	if (quit)
		memcpy(grown, children, quit * sizeof(*grown));
	for (child = 0; child < added; child++)
	{
		grown[quit + child] = children[quit];
		reference_set(&grown[quit + child].widget_tag, UI_WIDGET_DEFINITION_TAG, tags[child]);
		grown[quit + child].vertical_offset = (short)(children[quit].vertical_offset + child * spacing);
	}
	for (child = quit; child < count; child++)
	{
		grown[child + added] = children[child];
		grown[child + added].vertical_offset = (short)(children[child].vertical_offset + added * spacing);
	}
	list->child_widgets.address = grown;
	list->child_widgets.count = count + added;
	/* (the list draws within its bounds) */
	list->bounds.y1 = (short)(list->bounds.y1 + added * spacing);
	pause_list_growth = (short)(added * spacing);
	pause_widen = 0;
	/* every button the comfortable row of the Xbox look: the main menu's
	36 drawn on a 39 pitch, the list and box wide enough for them */
	{
		short old_height = list->bounds.y1 - list->bounds.y0;
		boolean styled = TRUE;

		for (child = 0; child < count + added && styled; child++)
		{
			if (grown[child].widget_tag.index == NONE)
				continue;
			styled = pause_row_style(tag_get(UI_WIDGET_DEFINITION_TAG, grown[child].widget_tag.index));
		}
		if (styled)
		{
			for (child = 0; child < count + added; child++)
				grown[child].vertical_offset = (short)(child * PAUSE_ROW_PITCH);
			list->bounds.y1 = (short)(list->bounds.y0 + (count + added) * PAUSE_ROW_PITCH);
			list->bounds.x1 = (short)(list->bounds.x0 + PAUSE_ROW_WIDTH);
			pause_list_growth = (short)(list->bounds.y1 - list->bounds.y0 - (old_height - added * spacing));
			pause_widen = PAUSE_ROW_WIDEN;
		}
	}
	return added;
}

/* the Xbox's own box: a widget of the three pausebox2 pieces */
static boolean pause_box_stock(struct ui_widget_definition const *box)
{
	struct ui_widget_child_reference const *pieces = box->child_widgets.address;

	return box->child_widgets.count == 3 && tag_name_ends(pieces[0].widget_tag.index, "\\pausebox2_left") &&
		tag_name_ends(pieces[1].widget_tag.index, "\\pausebox2_left_center") &&
		tag_name_ends(pieces[2].widget_tag.index, "\\pausebox2_right");
}

/* the stock box's pieces drawn with the port's taller box: its frame for
the number of buttons */
static void pause_box_redraw(struct ui_widget_definition const *box, long buttons)
{
	static char const *const names[] = { "pause/pausebox_left", "pause/pausebox_center", "pause/pausebox_right" };
	struct ui_widget_child_reference const *pieces = box->child_widgets.address;
	long piece;

	for (piece = 0; piece < 3; piece++)
	{
		struct ui_widget_definition *definition = tag_get(UI_WIDGET_DEFINITION_TAG, pieces[piece].widget_tag.index);
		long bitmap = find(names[piece], build.menus->bitmap_count, bitmap_name);
		struct bitmap_group *group;
		struct bitmap_group_sequence *sequence;

		if (bitmap == NONE)
			continue;
		group = bitmap_group_get(build.bitmap_tags[bitmap]);
		sequence = group->sequences.address;
		/* (one frame: the one for the number of buttons) */
		sequence->first_bitmap_index = (short)PIN(buttons - PAUSE_BOX_FIRST_BUTTONS, 0, group->bitmaps.count - 1);
		sequence->bitmap_count = 1;
		reference_set(&definition->background_bitmap, BITMAP_GROUP_TAG, build.bitmap_tags[bitmap]);
		/* (as tall as that frame's picture: its height is the box's, tools/port_settings.py) */
		definition->bounds.y1 = (short)(definition->bounds.y0 +
			((struct bitmap_data *)group->bitmaps.address)[sequence->first_bitmap_index].height);
		/* (wider for the wider rows: the strip longer, the right cap over) */
		if (piece == 1)
			definition->bounds.x1 = (short)(definition->bounds.x1 + pause_widen);
	}
	((struct ui_widget_child_reference *)pieces)[2].horizontal_offset += pause_widen;
}

static void pause_patch(struct cache_file_tag_instance *instances)
{
	long collection = tag_loaded('Soul', MULTIPLAYER_COLLECTION);
	long quit_function = ui_function_named("mp game player quit");
	boolean host = global_network_game_server_get() != NULL;
	struct tag_block const *screens;
	long patched_list = NONE, added = 0, buttons = 0, screen;
	boolean box_redrawn = FALSE;

	if (collection == NONE || quit_function == NONE)
		return;
	screens = tag_get('Soul', collection);
	for (screen = 0; screen < screens->count; screen++)
	{
		long screen_tag = ((struct tag_reference const *)screens->address)[screen].index;
		struct ui_widget_definition *definition;
		struct ui_widget_child_reference *children;
		long child, list_child = NONE, box_child = NONE;
		short grow, list_top;

		if (screen_tag == NONE)
			continue;
		definition = tag_get(UI_WIDGET_DEFINITION_TAG, screen_tag);
		children = definition->child_widgets.address;
		for (child = 0; child < definition->child_widgets.count && list_child == NONE; child++)
		{
			struct ui_widget_definition *list;
			long quit;

			if (children[child].widget_tag.index == NONE)
				continue;
			list = tag_get(UI_WIDGET_DEFINITION_TAG, children[child].widget_tag.index);
			if (list->type != _widget_type_column_list)
				continue;
			/* (one list, which the screens share: patched once) */
			if (children[child].widget_tag.index == patched_list)
			{
				list_child = child;
				continue;
			}
			quit = pause_quit_button(list, quit_function);
			if (quit == NONE || patched_list != NONE)
				continue;
			added = pause_list_patch(instances, list, quit, host);
			if (!added)
				return;
			buttons = list->child_widgets.count;
			patched_list = children[child].widget_tag.index;
			list_child = child;
		}
		if (list_child == NONE)
			continue;
		for (child = 0; child < definition->child_widgets.count; child++)
		{
			if (child != list_child && children[child].widget_tag.index != NONE &&
				pause_box_stock(tag_get(UI_WIDGET_DEFINITION_TAG, children[child].widget_tag.index)))
			{
				box_child = child;
			}
		}
		/* the stock box: taller, centred where it was, the list with it, and
		what is below it moved down; else only what is below the list */
		grow = pause_list_growth;
		list_top = children[list_child].vertical_offset;
		for (child = 0; child < definition->child_widgets.count; child++)
		{
			if (box_child != NONE && (child == box_child || child == list_child))
			{
				children[child].vertical_offset -= grow / 2;
				/* (wider: kept centred where the old box was) */
				children[child].horizontal_offset -= pause_widen / 2;
				if (child == list_child && pause_widen)
					children[child].vertical_offset -= PAUSE_LIST_RAISE;
			}
			else if (children[child].vertical_offset > list_top)
			{
				children[child].vertical_offset += box_child != NONE ? grow - grow / 2 : grow;
				if (box_child != NONE && pause_widen)
					children[child].vertical_offset -= PAUSE_LEGEND_RAISE;
			}
		}
		if (box_child != NONE && !box_redrawn)
		{
			pause_box_redraw(tag_get(UI_WIDGET_DEFINITION_TAG, children[box_child].widget_tag.index), buttons);
			box_redrawn = TRUE;
		}
	}
	if (patched_list != NONE)
		platform_log("menus: the pause menu has SETTINGS%s", host ? " and END GAME" : "");
}

/* ---------- the patch table (the Xbox look's, in ui.map)

Each <patch> (halo_menus.h) changes one of the map's column lists on one of
its screens: rows added after or before a row, taken out, or replaced. An
added or replacing row is a copy of a row of the map's (its look, bounds,
font, color and sounds) with its own name, its own text, and only A and
Start, which run its function (run=) and open its screen (open=), and
created if it has one; the copy is one of our tags, so it may run the port's
functions, which a widget of the map's may not.

The Xbox's lists keep a row's place in its own bounds, the child reference's
offset adding to it, so a row is at the list's offset plus its bounds' top
plus its offset. A row put after another is a row's pitch below it, the
pitch being how far that row is below the one before it (or pitch=); the
rows after it move down by the pitch, and so do the screen's children whose
top is at or below the new row, above the footer (footer=, else the screen's
a_butn) and left of the list's right edge (the separator lines, not the
legend or the profile's name). Taking a row out moves them up. The rows have
to fit above the footer.

The lists show a description and picture by the focused row's number. A
patched list's rows keep the numbers they had (pc_menu_patch_list_index); a
row with a description or picture gets the next number past the
description's strings and the picture's frames, its text and frame added to
grown copies of their blocks. picture= is a frame of the picture's own by
its number, or png: and one of our PNGs, drawn at its first frame's size.
port: bitmap: names another bitmap whose first frame is copied.

Anything that does not resolve, does not fit or is not the shape the patch
expects is logged and that patch is not made: its list stays the map's. The
tags its rows would have used stay empty. */

#define PATCH_MAXIMUM_ROWS 64
#define PATCH_FOOTER_DEFAULT 480

/* a description panel's text and picture, and the number past both */
struct patch_panel
{
	boolean resolved;
	struct string_list *strings;
	struct bitmap_group *group;
	struct bitmap_group_sequence *sequence;
	long group_tag;
	short frames;
	short base;
};

/* a patch under way: the list's rows and the screen's children's offsets
as they will be, and what it makes, none of it written until it all holds */
struct patch_work
{
	struct halo_menu_patch const *patch;
	struct ui_widget_definition *screen, *list;
	long list_tag;
	long list_child;
	short list_x, list_y;
	struct ui_widget_child_reference rows[PATCH_MAXIMUM_ROWS];
	struct ui_widget_definition const *definitions[PATCH_MAXIMUM_ROWS];
	char const *names[PATCH_MAXIMUM_ROWS];
	/* each row's tag in the map (a replaced row's too), NONE for one added */
	long map_tags[PATCH_MAXIMUM_ROWS];
	short descriptions[PATCH_MAXIMUM_ROWS];
	/* the name of the row of this patch (removed again) whose description a row shows while it is disabled
	(alternate=), NULL for a row with none */
	char const *alternate_names[PATCH_MAXIMUM_ROWS];
	/* the rows this patch removed, with the descriptions they had: what alternate= names */
	char const *removed_names[PATCH_MAXIMUM_ROWS];
	short removed_descriptions[PATCH_MAXIMUM_ROWS];
	long removed_count;
	/* each row's first help line in the description text: a map row's where the map put it (its
	spinner's own strings follow those of the rows before it in the map's order), an added row's
	after the map's own lines, NONE for a row with none */
	short help_lines[PATCH_MAXIMUM_ROWS];
	/* and how many lines it has: one a value, or one for the whole row */
	short help_lengths[PATCH_MAXIMUM_ROWS];
	long count;
	short *screen_y;
	short footer, right;
	/* the rows made: their tags, definitions, names and texts */
	long made_widgets[PATCH_MAXIMUM_ROWS], made_texts[PATCH_MAXIMUM_ROWS];
	struct ui_widget_definition *made_definitions[PATCH_MAXIMUM_ROWS];
	/* rows="tall": each row's definition to make tall when the patch is written (NULL: none, ours or already
	tall), and its art; a patch that fails before it is written leaves the map's rows as they were */
	struct ui_widget_definition *tall_definitions[PATCH_MAXIMUM_ROWS];
	long tall_art[PATCH_MAXIMUM_ROWS];
	short tall_shift;
	char const *made_names[PATCH_MAXIMUM_ROWS], *made_strings[PATCH_MAXIMUM_ROWS];
	long made_count;
	/* the help strings of the rows that are our widgets, added in order to the description's text */
	struct string_list *help_strings;
	char const *helps[PATCH_MAXIMUM_ROWS];
	long help_count;
	/* the descriptions and pictures added, from panel.base */
	struct patch_panel panel;
	char const *added_descriptions[PATCH_MAXIMUM_ROWS], *added_pictures[PATCH_MAXIMUM_ROWS];
	long added_count;
};

static boolean patch_fail(struct patch_work const *work, char const *file, long line, char const *message,
	char const *detail)
{
	halo_menus_log(file, line, message, detail);
	platform_log("menus: " HOST_LOG_PRIVATE ":%ld: the patch of %s is not made; the list stays the map's", work->patch->file,
		work->patch->line, work->patch->list);
	return FALSE;
}

/* a widget an open= names: ours by its name, or the map's by its path */
static long widget_tag_lookup(char const *name)
{
	long index;

	if (strchr(name, '\\'))
		return tag_loaded(UI_WIDGET_DEFINITION_TAG, name);
	index = widget_named(name);
	return index == NONE ? NONE : build.widget_tags[index];
}

static short patch_row_y(struct patch_work const *work, long row)
{
	return (short)(work->list_y + work->definitions[row]->bounds.y0 + work->rows[row].vertical_offset);
}

static short patch_row_x(struct patch_work const *work, long row)
{
	return (short)(work->list_x + work->definitions[row]->bounds.x0 + work->rows[row].horizontal_offset);
}

/* a row by the map's path (a replaced one too) or by a patch row's name,
or NONE */
static long patch_row_find(struct patch_work const *work, char const *name)
{
	long row, tag = strchr(name, '\\') ? tag_loaded(UI_WIDGET_DEFINITION_TAG, name) : NONE;

	for (row = 0; row < work->count; row++)
	{
		if (tag != NONE ? work->map_tags[row] == tag : work->names[row] && !strcmp(work->names[row], name))
			return row;
	}
	return NONE;
}

/* how far apart the rows are at row: the patch row's pitch=, else how far
it is below the row before it (or the second below the first), else its
height */
static short patch_pitch(struct patch_work const *work, struct halo_menu_patch_row const *source, long row,
	struct ui_widget_definition const *model)
{
	if (source->has_pitch)
		return (short)source->pitch;
	if (row >= 1 && row < work->count)
		return (short)(patch_row_y(work, row) - patch_row_y(work, row - 1));
	if (work->count >= 2)
		return (short)(patch_row_y(work, 1) - patch_row_y(work, 0));
	return (short)(model->bounds.y1 - model->bounds.y0);
}

/* moves the screen's children between top and the footer, left of the
list's right edge, by delta (at_top: those at top too) */
static void patch_screen_move(struct patch_work *work, short top, boolean at_top, short delta)
{
	struct ui_widget_child_reference const *children = work->screen->child_widgets.address;
	long child;

	for (child = 0; child < work->screen->child_widgets.count; child++)
	{
		struct ui_widget_definition const *definition;
		short y, x;

		if (child == work->list_child || children[child].widget_tag.index == NONE)
			continue;
		definition = tag_get(UI_WIDGET_DEFINITION_TAG, children[child].widget_tag.index);
		y = (short)(definition->bounds.y0 + work->screen_y[child]);
		x = (short)(definition->bounds.x0 + children[child].horizontal_offset);
		if ((y > top || (at_top && y == top)) && y < work->footer && x < work->right)
			work->screen_y[child] = (short)(work->screen_y[child] + delta);
	}
}

/* the list's description panel: its text's string list and its picture's
bitmap, each if it has one, and the number past both */
static boolean patch_panel_resolve(struct patch_work *work, struct halo_menu_patch_row const *source)
{
	struct patch_panel *panel = &work->panel;
	struct ui_widget_definition const *description;
	struct ui_widget_child_reference const *children;
	long child;
	short strings = 0;

	if (panel->resolved)
		return TRUE;
	if (work->list->extended_description_widget.index == NONE)
		return patch_fail(work, source->file, source->line, "the list has no description for", source->name);
	description = tag_get(UI_WIDGET_DEFINITION_TAG, work->list->extended_description_widget.index);
	children = description->child_widgets.address;
	for (child = 0; child < description->child_widgets.count; child++)
	{
		struct ui_widget_definition const *part;

		if (children[child].widget_tag.index == NONE)
			continue;
		part = tag_get(UI_WIDGET_DEFINITION_TAG, children[child].widget_tag.index);
		if (part->type == _widget_type_text_box && part->text_label_string_list.index != NONE && !panel->strings)
			panel->strings = tag_get(UNICODE_STRING_LIST_TAG, part->text_label_string_list.index);
		else if (part->type == _widget_type_container && part->background_bitmap.index != NONE && !panel->group)
		{
			panel->group_tag = part->background_bitmap.index;
			panel->group = bitmap_group_get(part->background_bitmap.index);
		}
	}
	if (panel->group)
	{
		/* (a frame is the first sequence's, which has to end the bitmaps for
		one to be added to it) */
		if (panel->group->sequences.count > 0)
		{
			panel->sequence = panel->group->sequences.address;
			if (panel->sequence->bitmap_count <= 0 ||
				panel->sequence->first_bitmap_index + panel->sequence->bitmap_count != panel->group->bitmaps.count)
			{
				return patch_fail(work, source->file, source->line,
					"the description's picture is not one sequence at the end of its bitmaps for", source->name);
			}
			panel->frames = panel->sequence->bitmap_count;
		}
		else
		{
			panel->frames = (short)panel->group->bitmaps.count;
		}
		if (panel->frames <= 0)
			return patch_fail(work, source->file, source->line, "the description's picture has no frames for",
				source->name);
	}
	if (panel->strings)
		strings = (short)panel->strings->strings.count;
	panel->base = strings > panel->frames ? strings : panel->frames;
	panel->resolved = TRUE;
	return TRUE;
}

/* a row like the model (its look, bounds, font, color and sounds), named
name, with its own text and only A and Start (running run, opening open)
and created (running created) if given: the model's other handlers, game
data inputs and conditional widgets are not the row's */
static struct ui_widget_definition *patch_row_build(struct ui_widget_definition const *model, char const *name,
	long text_tag, long run, long open, long created, long bitmap)
{
	struct ui_widget_definition *row = allocate(sizeof(*row));
	long count = created != NONE ? 3 : 2, handler;
	struct ui_widget_event_handler_reference *handlers = allocate(count * sizeof(*handlers));
	struct ui_widget_event_handler_reference const *model_handlers = model->event_handlers.address;
	struct tag_reference sound;
	short const events[3] =
	{
		(short)name_index("a", event_names, NUMBEROF(event_names)),
		(short)name_index("start", event_names, NUMBEROF(event_names)),
		(short)name_index("created", event_names, NUMBEROF(event_names)),
	};

	if (!row || !handlers)
		return NULL;
	memcpy(row, model, sizeof(*row));
	memset(row->name, 0, sizeof(row->name));
	strncpy(row->name, name, sizeof(row->name) - 1);
	reference_set_pending(&row->text_label_string_list, UNICODE_STRING_LIST_TAG, text_tag);
	/* (a picture of its own, which the main menu's labels are) */
	if (bitmap != NONE)
		reference_set(&row->background_bitmap, BITMAP_GROUP_TAG, bitmap);
	row->string_list_index = 0;
	row->game_data_inputs.count = 0;
	row->game_data_inputs.address = NULL;
	row->conditional_widgets.count = 0;
	row->conditional_widgets.address = NULL;
	/* (A's sound, the model's) */
	reference_clear(&sound, SOUND_TAG);
	for (handler = 0; handler < model->event_handlers.count; handler++)
	{
		if (model_handlers[handler].event_type == events[0])
		{
			sound = model_handlers[handler].sound_effect;
			break;
		}
	}
	for (handler = 0; handler < count; handler++)
	{
		struct ui_widget_event_handler_reference *made = &handlers[handler];

		made->event_type = events[handler];
		reference_clear(&made->widget_tag, UI_WIDGET_DEFINITION_TAG);
		reference_clear(&made->sound_effect, SOUND_TAG);
		if (handler == 2)
		{
			made->flags = FLAG(_event_handler_run_function_bit);
			made->function = (short)created;
			continue;
		}
		made->sound_effect = sound;
		if (run != NONE)
		{
			made->flags |= FLAG(_event_handler_run_function_bit);
			made->function = (short)run;
		}
		if (open != NONE)
		{
			made->flags |= FLAG(_event_handler_open_widget_bit);
			reference_set(&made->widget_tag, UI_WIDGET_DEFINITION_TAG, open);
			/* (opened only when the function succeeds) */
			if (run != NONE)
				made->flags |= FLAG(_event_handler_try_to_branch_on_failure_bit);
		}
	}
	row->event_handlers.count = count;
	row->event_handlers.address = handlers;
	return row;
}

/* a <row> or <replace>: its tags, its functions and screen, and its
definition, made (not yet in the table) */
static struct ui_widget_definition *patch_row_make(struct patch_work *work, struct halo_menu_patch_row const *source,
	struct ui_widget_definition const *model, long *widget_tag)
{
	long run = NONE, open = NONE, created = NONE, text_tag, bitmap = NONE;
	struct ui_widget_definition *definition;

	if (patch_row_find(work, source->name) != NONE)
		return patch_fail(work, source->file, source->line, "two rows are named", source->name), NULL;
	if (source->run && (run = function_lookup(source->run)) == NONE)
		return patch_fail(work, source->file, source->line, "there is no event handler function", source->run), NULL;
	if (source->created && (created = function_lookup(source->created)) == NONE)
	{
		return patch_fail(work, source->file, source->line, "there is no event handler function", source->created),
			NULL;
	}
	if (source->open && (open = widget_tag_lookup(source->open)) == NONE)
		return patch_fail(work, source->file, source->line, "there is no widget named", source->open), NULL;
	if (source->bitmap)
	{
		long index = find(source->bitmap, build.menus->bitmap_count, bitmap_name);

		bitmap = index == NONE ? NONE : build.bitmap_tags[index];
	}
	if (source->bitmap && bitmap == NONE)
		return patch_fail(work, source->file, source->line, "there is no bitmap named", source->bitmap), NULL;
	if (work->made_count >= PATCH_MAXIMUM_ROWS)
		return patch_fail(work, source->file, source->line, "a patch makes too many rows:", source->name), NULL;
	*widget_tag = next_tag();
	text_tag = next_tag();
	if (*widget_tag == NONE || text_tag == NONE)
		return patch_fail(work, source->file, source->line, "there is no tag left for", source->name), NULL;
	definition = patch_row_build(model, source->name, text_tag, run, open, created, bitmap);
	if (!definition)
		return patch_fail(work, source->file, source->line, "out of memory for", source->name), NULL;
	work->made_widgets[work->made_count] = *widget_tag;
	work->made_texts[work->made_count] = text_tag;
	work->made_definitions[work->made_count] = definition;
	work->made_names[work->made_count] = source->name;
	work->made_strings[work->made_count] = source->text;
	work->made_count++;
	return definition;
}

/* the map's widget a row is modeled on, by its path */
static struct ui_widget_definition const *patch_model(struct patch_work const *work,
	struct halo_menu_patch_row const *source)
{
	long tag = tag_loaded(UI_WIDGET_DEFINITION_TAG, source->model);

	if (tag == NONE)
		return patch_fail(work, source->file, source->line, "the map has no widget", source->model), NULL;
	return tag_get(UI_WIDGET_DEFINITION_TAG, tag);
}

/* the help lines a map row's values have in its list's description: its spinner's own strings */
static short patch_row_help_count(struct ui_widget_definition const *row)
{
	struct ui_widget_child_reference const *children = row->child_widgets.address;

	for (long child = 0; child < row->child_widgets.count; child++)
	{
		struct ui_widget_definition const *part;
		struct string_list const *strings;

		if (children[child].widget_tag.index == NONE)
			continue;
		part = tag_get(UI_WIDGET_DEFINITION_TAG, children[child].widget_tag.index);
		if (!part || part->type != _widget_type_spinner_list || part->text_label_string_list.index == NONE)
			continue;
		strings = tag_get(UNICODE_STRING_LIST_TAG, part->text_label_string_list.index);
		return strings ? (short)strings->strings.count : 0;
	}
	return 0;
}

/* the lines a help= takes (one per '|'-separated value) */
static long patch_help_text_pieces(char const *help)
{
	long pieces = 1;

	for (char const *bar = strchr(help, '|'); bar; bar = strchr(bar + 1, '|'))
		pieces++;
	return pieces;
}

/* the lines the helps added so far take */
static long patch_help_pieces(struct patch_work const *work)
{
	long pieces = 0;

	for (long index = 0; index < work->help_count; index++)
		pieces += patch_help_text_pieces(work->helps[index]);
	return pieces;
}

/* the description a row shows while it is disabled (alternate=): the one the removed row of that name had; NONE for
a row that names none, and for a name this patch did not remove (which fails the patch: patch_apply) */
static short patch_alternate_description(struct patch_work const *work, long row)
{
	long removed;

	if (!work->alternate_names[row])
		return NONE;
	for (removed = 0; removed < work->removed_count; removed++)
	{
		if (work->removed_names[removed] && !strcmp(work->removed_names[removed], work->alternate_names[row]))
			return work->removed_descriptions[removed];
	}
	return NONE;
}

static boolean patch_row_add(struct patch_work *work, struct halo_menu_patch_row const *source)
{
	char const *anchor_name = source->after ? source->after : source->before;
	long anchor = patch_row_find(work, anchor_name), at, row, widget_tag;
	short help_line = NONE, help_length = 0;
	struct ui_widget_definition const *model;
	struct ui_widget_definition *definition;
	struct ui_widget_child_reference reference;
	short pitch, y, x, description = NONE;

	if (anchor == NONE)
		return patch_fail(work, source->file, source->line, "the list has no row", anchor_name);
	if (work->count >= PATCH_MAXIMUM_ROWS)
		return patch_fail(work, source->file, source->line, "the list has too many rows for", source->name);
	/* (after the row, or before it: after the one before it) */
	at = source->after ? anchor + 1 : anchor;
	anchor = at - 1;
	model = source->model ? patch_model(work, source) : work->definitions[anchor >= 0 ? anchor : at];
	if (!model)
		return FALSE;
	pitch = patch_pitch(work, source, anchor >= 0 ? anchor : at, model);
	if (pitch <= 0)
		return patch_fail(work, source->file, source->line, "the rows are not one below another at", anchor_name);
	y = anchor >= 0 ? (short)(patch_row_y(work, anchor) + pitch) : patch_row_y(work, at);
	x = patch_row_x(work, anchor >= 0 ? anchor : at);
	if (source->widget)
	{
		/* (one of our widgets as it is: no copy, no tags of its own, no description) */
		if (patch_row_find(work, source->name) != NONE)
			return patch_fail(work, source->file, source->line, "two rows are named", source->name);
		widget_tag = strchr(source->widget, '\\') ? NONE : widget_tag_lookup(source->widget);
		definition = widget_tag == NONE ? NULL : tag_get(UI_WIDGET_DEFINITION_TAG, widget_tag);
		if (!definition)
			return patch_fail(work, source->file, source->line, "there is no widget named", source->widget);
		if (source->help)
		{
			/* (a list whose description is one text, which its rows' values' strings follow in turn: those of a
			row added at the end go after the map's) */
			struct ui_widget_definition const *text = work->list->extended_description_widget.index == NONE ? NULL :
				tag_get(UI_WIDGET_DEFINITION_TAG, work->list->extended_description_widget.index);

			if (!text || text->type != _widget_type_text_box || text->text_label_string_list.index == NONE)
				return patch_fail(work, source->file, source->line, "the list's description is not one text for",
					source->name);
			work->help_strings = tag_get(UNICODE_STRING_LIST_TAG, text->text_label_string_list.index);
			work->helps[work->help_count++] = source->help;
			/* (its lines follow the map's own and those of the rows added before it) */
			help_length = (short)patch_help_text_pieces(source->help);
			help_line = (short)(work->help_strings->strings.count + patch_help_pieces(work) - help_length);
		}
	}
	else
	{
		if (source->description || source->picture)
		{
			if (!patch_panel_resolve(work, source))
				return FALSE;
			if (source->description && !work->panel.strings)
				return patch_fail(work, source->file, source->line, "the list's description has no text for", source->name);
			if (work->panel.group && !source->picture)
				return patch_fail(work, source->file, source->line, "the list's description has a picture: give one for",
					source->name);
			if (source->picture && !work->panel.group)
				return patch_fail(work, source->file, source->line, "the list's description has no picture for", source->name);
			if (source->picture && strncmp(source->picture, "png:", 4) && strncmp(source->picture, "bitmap:", 7) &&
				atol(source->picture) >= work->panel.frames)
				return patch_fail(work, source->file, source->line, "the picture has no such frame:", source->picture);
			if (work->panel.base + work->added_count > 32767)
				return patch_fail(work, source->file, source->line, "too many descriptions for", source->name);
			description = (short)(work->panel.base + work->added_count);
		}
		definition = patch_row_make(work, source, model, &widget_tag);
		if (!definition)
			return FALSE;
	}
	if (description != NONE)
	{
		work->added_descriptions[work->added_count] = source->description;
		work->added_pictures[work->added_count] = source->picture;
		work->added_count++;
	}
	/* (as the row it is put by, at its place) */
	reference = work->rows[anchor >= 0 ? anchor : at];
	/* (the conditions of the row it is put by, menu_live_rows.h, are not this row's) */
	reference.flags &= ~(long)(MENU_SHOWN_MASK | MENU_DISABLED_MASK);
	if (source->disabled_when)
		reference.flags |= (long)menu_disabled_when_flag(source->disabled_when);
	if (source->widget)
		reference_set(&reference.widget_tag, UI_WIDGET_DEFINITION_TAG, widget_tag);
	else
		reference_set_pending(&reference.widget_tag, UI_WIDGET_DEFINITION_TAG, widget_tag);
	memset(reference.name, 0, sizeof(reference.name));
	strncpy(reference.name, source->name, sizeof(reference.name) - 1);
	reference.vertical_offset = (short)(y - work->list_y - definition->bounds.y0);
	reference.horizontal_offset = (short)(x - work->list_x - definition->bounds.x0);
	for (row = at; row < work->count; row++)
		work->rows[row].vertical_offset = (short)(work->rows[row].vertical_offset + pitch);
	patch_screen_move(work, y, TRUE, pitch);
	for (row = work->count; row > at; row--)
	{
		work->rows[row] = work->rows[row - 1];
		work->definitions[row] = work->definitions[row - 1];
		work->names[row] = work->names[row - 1];
		work->map_tags[row] = work->map_tags[row - 1];
		work->descriptions[row] = work->descriptions[row - 1];
		work->alternate_names[row] = work->alternate_names[row - 1];
		work->help_lines[row] = work->help_lines[row - 1];
		work->help_lengths[row] = work->help_lengths[row - 1];
	}
	work->help_lines[at] = help_line;
	work->help_lengths[at] = help_length;
	work->rows[at] = reference;
	work->definitions[at] = definition;
	work->names[at] = source->name;
	work->map_tags[at] = NONE;
	work->descriptions[at] = description;
	work->alternate_names[at] = source->alternate;
	work->count++;
	return TRUE;
}

/* a screen child (a button bar, say) that is not a list row: it is taken out of
the screen's children, and the list's index and the saved offsets follow it.
Returns FALSE if the screen has no such child. */
static boolean patch_screen_child_remove(struct patch_work *work, char const *name)
{
	struct ui_widget_child_reference *children = work->screen->child_widgets.address;
	long child, last, removed, wanted = strchr(name, '\\') ? tag_loaded(UI_WIDGET_DEFINITION_TAG, name) : NONE;

	if (wanted == NONE)
		return FALSE;
	for (child = 0; child < work->screen->child_widgets.count; child++)
	{
		if (child != work->list_child && children[child].widget_tag.index == wanted)
			break;
	}
	if (child >= work->screen->child_widgets.count)
		return FALSE;
	last = work->screen->child_widgets.count - 1;
	removed = child;
	for (; child < last; child++)
	{
		children[child] = children[child + 1];
		work->screen_y[child] = work->screen_y[child + 1];
	}
	work->screen->child_widgets.count = last;
	if (work->list_child > removed)
		work->list_child--;
	return TRUE;
}

static boolean patch_row_remove(struct patch_work *work, struct halo_menu_patch_row const *source)
{
	long removed = patch_row_find(work, source->child), row;
	short pitch, y;

	if (removed == NONE && patch_screen_child_remove(work, source->child))
		return TRUE;
	if (removed == NONE)
		return patch_fail(work, source->file, source->line, "the list has no row", source->child);
	pitch = patch_pitch(work, source, removed, work->definitions[removed]);
	if (pitch <= 0)
		return patch_fail(work, source->file, source->line, "the rows are not one below another at", source->child);
	y = patch_row_y(work, removed);
	if (work->removed_count < PATCH_MAXIMUM_ROWS)
	{
		work->removed_names[work->removed_count] = work->names[removed];
		work->removed_descriptions[work->removed_count++] = work->descriptions[removed];
	}
	for (row = removed; row + 1 < work->count; row++)
	{
		work->rows[row] = work->rows[row + 1];
		work->definitions[row] = work->definitions[row + 1];
		work->names[row] = work->names[row + 1];
		work->map_tags[row] = work->map_tags[row + 1];
		work->descriptions[row] = work->descriptions[row + 1];
		work->alternate_names[row] = work->alternate_names[row + 1];
		work->help_lines[row] = work->help_lines[row + 1];
		work->help_lengths[row] = work->help_lengths[row + 1];
		work->rows[row].vertical_offset = (short)(work->rows[row].vertical_offset - pitch);
	}
	work->count--;
	patch_screen_move(work, y, FALSE, (short)-pitch);
	return TRUE;
}

/* a row the map has is disabled while a condition holds (<disable child= when= alternate=>) */
static boolean patch_row_disable(struct patch_work *work, struct halo_menu_patch_row const *source)
{
	long row = patch_row_find(work, source->child);

	if (row == NONE)
		return patch_fail(work, source->file, source->line, "the list has no row", source->child);
	work->rows[row].flags |= (long)menu_disabled_when_flag(source->disabled_when);
	work->alternate_names[row] = source->alternate;
	return TRUE;
}

static boolean patch_row_replace(struct patch_work *work, struct halo_menu_patch_row const *source)
{
	long replaced = patch_row_find(work, source->child), widget_tag;
	struct ui_widget_definition const *model;
	struct ui_widget_definition *definition;
	short y, x;

	if (replaced == NONE)
		return patch_fail(work, source->file, source->line, "the list has no row", source->child);
	model = source->model ? patch_model(work, source) : work->definitions[replaced];
	if (!model)
		return FALSE;
	y = patch_row_y(work, replaced);
	x = patch_row_x(work, replaced);
	definition = patch_row_make(work, source, model, &widget_tag);
	if (!definition)
		return FALSE;
	/* (in its place, keeping its description) */
	reference_set_pending(&work->rows[replaced].widget_tag, UI_WIDGET_DEFINITION_TAG, widget_tag);
	memset(work->rows[replaced].name, 0, sizeof(work->rows[replaced].name));
	strncpy(work->rows[replaced].name, source->name, sizeof(work->rows[replaced].name) - 1);
	work->rows[replaced].vertical_offset = (short)(y - work->list_y - definition->bounds.y0);
	work->rows[replaced].horizontal_offset = (short)(x - work->list_x - definition->bounds.x0);
	work->definitions[replaced] = definition;
	work->names[replaced] = source->name;
	work->help_lines[replaced] = NONE;
	work->help_lengths[replaced] = 0;
	return TRUE;
}

/* the text, as a string list entry of ours */
static boolean patch_string_set(struct string_list_entry *entry, char const *text)
{
	long length = (long)strlen(text);
	unsigned short *characters = allocate((length * 2 + 2) * sizeof(unsigned short));

	if (!characters)
		return FALSE;
	entry->string.size = halo_menus_utf16(text, characters, length * 2 + 2) * (long)sizeof(unsigned short);
	entry->string.address = characters;
	return TRUE;
}

/* the panel's strings and frames, grown to the added ones' numbers: those
between its own and panel.base empty (strings) or its first frame */
static boolean patch_panel_write(struct patch_work *work)
{
	struct patch_panel const *panel = &work->panel;
	long count = panel->base + work->added_count, index, total = 0;
	struct string_list_entry *entries = NULL;
	struct bitmap_data *bitmaps = NULL;

	if (panel->strings)
	{
		entries = allocate(count * sizeof(*entries));
		long own = panel->strings->strings.count;

		if (!entries)
			return FALSE;
		if (own)
			memcpy(entries, panel->strings->strings.address, own * sizeof(*entries));
		for (index = own; index < count; index++)
		{
			char const *text = index >= panel->base ? work->added_descriptions[index - panel->base] : NULL;

			if (!patch_string_set(&entries[index], text ? text : ""))
				return FALSE;
		}
	}
	if (panel->group)
	{
		long first = panel->sequence ? panel->sequence->first_bitmap_index : 0;
		long own = panel->group->bitmaps.count;
		struct bitmap_data const *frames = panel->group->bitmaps.address;

		total = first + count;
		bitmaps = allocate(total * sizeof(*bitmaps));
		if (!bitmaps)
			return FALSE;
		memcpy(bitmaps, frames, own * sizeof(*bitmaps));
		for (index = first + panel->frames; index < total; index++)
		{
			char const *picture = index - first >= panel->base ?
				work->added_pictures[index - first - panel->base] : NULL;

			/* (a frame of its own: a copy, which the texture cache loads as
			its own; or one of our PNGs, at its first frame's size) */
			if (picture && !strncmp(picture, "png:", 4))
			{
				memset(&bitmaps[index], 0, sizeof(bitmaps[index]));
				if (!png_frame_build(&bitmaps[index], panel->group_tag, picture + 4, frames[first].width,
					frames[first].height))
				{
					return FALSE;
				}
				continue;
			}
			/* port: reuse a named bitmap's first frame for diagrams from another list. */
			if (picture && !strncmp(picture, "bitmap:", 7))
			{
				long tag = tag_named(BITMAP_GROUP_TAG, picture + 7, work->patch->file, work->patch->line);
				struct bitmap_group *group;

				if (tag == NONE)
					return FALSE;
				group = bitmap_group_get(tag);
				if (group->bitmaps.count < 1)
					return FALSE;
				bitmaps[index] = ((struct bitmap_data *)group->bitmaps.address)[0];
				{
					struct bitmap_data const *frame = group->bitmaps.address;
					short x, y, width, height;

					if (pc_menu_frame_placement(frame, &x, &y, &width, &height))
					{
						struct menu_frame_placement *placements = realloc(menu_tags.placements,
							(menu_tags.placement_count + 1) * sizeof(*placements));

						if (!placements)
							return FALSE;
						menu_tags.placements = placements;
						placements[menu_tags.placement_count++] = (struct menu_frame_placement){
							&bitmaps[index], x, y, width, height };
					}
				}
			}
			else
				bitmaps[index] = frames[first + (picture ? atol(picture) : 0)];
			bitmaps[index].cache_block_index = NONE;
			bitmaps[index].base_address = NULL;
		}
		/* (each frame's texture is loaded again, from its new place) */
		for (index = 0; index < own; index++)
		{
			bitmaps[index].cache_block_index = NONE;
			bitmaps[index].base_address = NULL;
		}
	}
	/* Commit both blocks only after every string and frame has been built. */
	if (panel->strings)
	{
		panel->strings->strings.address = entries;
		panel->strings->strings.count = count;
	}
	if (panel->group)
	{
		panel->group->bitmaps.address = bitmaps;
		panel->group->bitmaps.count = total;
		if (panel->sequence)
			panel->sequence->bitmap_count = (short)count;
	}
	return TRUE;
}

/* the help strings of the rows that are our widgets, added after the description text's own, in order */
static boolean patch_help_write(struct patch_work *work)
{
	long own = work->help_strings->strings.count, count = own, index, piece;
	struct string_list_entry *entries;

	for (index = 0; index < work->help_count; index++)
	{
		count++;
		for (char const *bar = strchr(work->helps[index], '|'); bar; bar = strchr(bar + 1, '|'))
			count++;
	}
	entries = allocate(count * sizeof(*entries));
	if (!entries)
		return FALSE;
	if (own)
		memcpy(entries, work->help_strings->strings.address, own * sizeof(*entries));
	for (index = 0, piece = own; index < work->help_count; index++)
	{
		char const *start = work->helps[index], *bar;

		do
		{
			char text[256];
			size_t length;

			bar = strchr(start, '|');
			length = bar ? (size_t)(bar - start) : strlen(start);
			if (length >= sizeof(text) || !(memcpy(text, start, length), text[length] = '\0', patch_string_set(&entries[piece++], text)))
				return FALSE;
			start = bar ? bar + 1 : NULL;
		} while (start);
	}
	work->help_strings->strings.address = entries;
	work->help_strings->strings.count = count;
	return TRUE;
}

/* The Siri Remote uses the empty card's A and the editors' DELETE rows.
Keep the Xbox's two-button legend at its normal right-aligned positions;
never change button_key itself, which other screens share. */
static void patch_remote_legends(void)
{
#if defined(HALO_IOS)
	char const *tv = getenv("HALO_HOST_TVOS");
	char const *screens[] = {
		"ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_select_screen",
		"ui\\shell\\main_menu\\settings_select\\multiplayer_setup\\playlist_select\\gametype_select_screen"
	};

	if (!tv || strcmp(tv, "1"))
		return;
	for (long screen = 0; screen < NUMBEROF(screens); screen++)
	{
		long tag = tag_loaded(UI_WIDGET_DEFINITION_TAG, screens[screen]);
		struct ui_widget_definition *definition;
		struct ui_widget_child_reference *children;
		long count = 0;

		if (tag == NONE)
			continue;
		definition = tag_get(UI_WIDGET_DEFINITION_TAG, tag);
		children = definition->child_widgets.address;
		for (long child = 0; child < definition->child_widgets.count; child++)
		{
			long index = children[child].widget_tag.index;

			if (tag_name_ends(index, "\\x_butn") || tag_name_ends(index, "\\=delete") ||
				tag_name_ends(index, "\\y_butn") || tag_name_ends(index, "\\=create_new"))
				continue;
			children[count++] = children[child];
		}
		definition->child_widgets.count = count;
	}
#endif
}

/* one patch: worked out whole, then written (the list's rows, the
screen's children's offsets, the rows' tags, the description's strings and
frames), or not made at all */
/* The standard tall row's geometry for each kind of the map's rows a patch makes tall: how far the row's content
(an option row's label and value, a picture row's text) moves down in the taller row, and whether the list keeps
the extra space the map leaves between some of its rows (a picture list's gap before its last row). */
struct menu_row_kind
{
	char const *name;
	short content_shift;
	boolean keep_gaps;
};

static struct menu_row_kind const menu_row_kinds[] =
{
	{ "option", MENU_COMFORTABLE_ROW_SHIFT, FALSE },
	{ "picture", MENU_PICTURE_ROW_SHIFT, TRUE },
};

static struct menu_row_kind const *menu_row_geometry(char const *kind)
{
	for (long index = 0; kind && index < NUMBEROF(menu_row_kinds); index++)
	{
		if (!strcmp(kind, menu_row_kinds[index].name))
			return &menu_row_kinds[index];
	}
	return NULL;
}

static long patch_tall_art(char const *name)
{
	long index = name ? find(name, build.menus->bitmap_count, bitmap_name) : NONE;

	return index == NONE ? NONE : build.bitmap_tags[index];
}

/* rows="tall": every row of the list becomes a standard tall row, in the order the patch left them. The rows
are set at the standard pitch from the first row's place (a picture list keeps the map's extra gaps: each row's
space above it beyond the list's closest pitch). A row of the map's own is changed where it is, so its tag and its
name stay what the game's handlers and the patch's own numbering look it up by: its height becomes the pitch, its
background the tall art (the first row's the top art, where given), and its content moves down by its kind's
shift. A row of ours is tall already. Done once for a row that several lists share. */
/* the row's definition if the patch made it as a copy of a map row (a <row> or <replace> without widget=), whose
tag is not yet in the map's tags; NULL for the map's own rows and for our widgets */
static struct ui_widget_definition *patch_row_copy(struct patch_work *work, long row)
{
	for (long made = 0; made < work->made_count; made++)
	{
		if (work->made_definitions[made] == work->definitions[row])
			return work->made_definitions[made];
	}
	return NULL;
}

/* the screen's widgets that stand in a gap between the list's rows (left of the list's right edge, below the first
row's top and above the last's), such as the line in the multiplayer type list's gap: each moves with the row below
it, from where the rows stood (was) to where they stand now */
static void patch_gap_widgets_follow(struct patch_work *work, short const *was)
{
	struct ui_widget_child_reference const *children = work->screen->child_widgets.address;
	long child, row;

	for (child = 0; child < work->screen->child_widgets.count && work->count > 1; child++)
	{
		struct ui_widget_definition const *definition;
		short y, x;

		if (child == work->list_child || children[child].widget_tag.index == NONE)
			continue;
		definition = tag_get(UI_WIDGET_DEFINITION_TAG, children[child].widget_tag.index);
		y = (short)(definition->bounds.y0 + work->screen_y[child]);
		x = (short)(definition->bounds.x0 + children[child].horizontal_offset);
		if (x >= work->right || y <= was[0] || y >= was[work->count - 1])
			continue;
		for (row = 1; row < work->count && was[row] <= y; row++)
			;
		work->screen_y[child] = (short)(work->screen_y[child] + patch_row_y(work, row) - was[row]);
	}
}

/* rows="tall", written: the rows patch_rows_tall chose made tall, each noted as a standard tall row */
static void patch_rows_tall_write(struct patch_work *work)
{
	long row;

	for (row = 0; row < work->count; row++)
	{
		struct ui_widget_definition *definition = work->tall_definitions[row];
		long tag = work->rows[row].widget_tag.index;

		/* (a map row the list shows twice is made tall once) */
		if (definition && !(tag != NONE && pc_menu_row_tall(tag)))
		{
			struct ui_widget_child_reference *parts = definition->child_widgets.address;
			long part;

			definition->bounds.y1 = (short)(definition->bounds.y0 + MENU_COMFORTABLE_PITCH);
			reference_set(&definition->background_bitmap, BITMAP_GROUP_TAG, work->tall_art[row]);
			if (definition->type == _widget_type_text_box)
				definition->vertical_offset = (short)(definition->vertical_offset + work->tall_shift);
			for (part = 0; part < definition->child_widgets.count; part++)
				parts[part].vertical_offset = (short)(parts[part].vertical_offset + work->tall_shift);
		}
		if (tag != NONE)
			row_tall_note(tag);
	}
}

/* rows="tall", worked out: where each row stands on the standard pitch and which definitions become tall (written
by patch_rows_tall_write, after the patch's last failure) */
static boolean patch_rows_tall(struct patch_work *work)
{
	struct halo_menu_patch const *patch = work->patch;
	struct menu_row_kind const *kind = menu_row_geometry(patch->row_kind);
	long art = patch_tall_art(patch->tall_art), top_art = patch->tall_top_art ? patch_tall_art(patch->tall_top_art) : art;
	long row;
	short first, closest = 32767, y[PATCH_MAXIMUM_ROWS];

	if (strcmp(patch->rows, "tall"))
		return patch_fail(work, patch->file, patch->line, "rows is tall, or not given:", patch->rows);
	if (!kind)
		return patch_fail(work, patch->file, patch->line, "rows=\"tall\" needs row_kind, option or picture:",
			patch->row_kind ? patch->row_kind : patch->list);
	if (art == NONE || top_art == NONE)
		return patch_fail(work, patch->file, patch->line, "rows=\"tall\" needs tall_art (and tall_top_art), bitmaps of ours:",
			art == NONE ? (patch->tall_art ? patch->tall_art : patch->list) : patch->tall_top_art);
	if (work->count < 1)
		return TRUE;
	for (row = 0; row < work->count; row++)
	{
		y[row] = patch_row_y(work, row);
		if (row > 0 && y[row] - y[row - 1] > 0 && y[row] - y[row - 1] < closest)
			closest = (short)(y[row] - y[row - 1]);
	}
	for (row = 1, first = y[0]; row < work->count; row++)
	{
		if (y[row] < first)
			first = y[row];
	}
	for (row = 0; row < work->count; row++)
	{
		long tag = work->rows[row].widget_tag.index;
		short gap = row > 0 && kind->keep_gaps && y[row] - y[row - 1] > closest ? (short)(y[row] - y[row - 1] - closest) : 0;
		short top = row > 0 ? (short)(patch_row_y(work, row - 1) + MENU_COMFORTABLE_PITCH + gap) : first;

		struct ui_widget_definition *definition = patch_row_copy(work, row);

		work->rows[row].vertical_offset = (short)(top - work->list_y - work->definitions[row]->bounds.y0);
		/* (the map's own row, once, where several lists show it; a copy made from one; never one of our widgets,
		which are tall already) */
		if (!definition && work->map_tags[row] == tag && tag != NONE && !pc_menu_row_tall(tag))
			definition = tag_get(UI_WIDGET_DEFINITION_TAG, tag);
		work->tall_definitions[row] = definition;
		work->tall_art[row] = row == 0 ? top_art : art;
	}
	work->tall_shift = kind->content_shift;
	patch_gap_widgets_follow(work, y);
	return TRUE;
}

static void option_columns_fit(struct ui_widget_definition const *list, char const *name);

static void patch_apply(struct cache_file_tag_instance *instances, struct halo_menu_patch const *patch)
{
	struct halo_menus const *menus = build.menus;
	struct patch_work *work = malloc(sizeof(*work));
	struct ui_widget_child_reference *children, *grown;
	long screen_tag, row, child, made, bottom;
	short help_line = 0;

	if (!work)
	{
		platform_log("menus: out of memory for the patch of %s", patch->list);
		return;
	}
	memset(work, 0, sizeof(*work));
	work->patch = patch;
	screen_tag = tag_loaded(UI_WIDGET_DEFINITION_TAG, patch->screen);
	work->list_tag = tag_loaded(UI_WIDGET_DEFINITION_TAG, patch->list);
	if (screen_tag == NONE || work->list_tag == NONE)
	{
		patch_fail(work, patch->file, patch->line, "the map has no widget",
			screen_tag == NONE ? patch->screen : patch->list);
		goto done;
	}
	for (made = 0; made < menu_tags.patch_index_count; made++)
	{
		if (menu_tags.patch_indices[made].list_tag == work->list_tag)
		{
			patch_fail(work, patch->file, patch->line, "a list is patched once:", patch->list);
			goto done;
		}
	}
	work->screen = tag_get(UI_WIDGET_DEFINITION_TAG, screen_tag);
	work->list = tag_get(UI_WIDGET_DEFINITION_TAG, work->list_tag);
	children = work->screen->child_widgets.address;
	work->list_child = NONE;
	for (child = 0; child < work->screen->child_widgets.count && work->list_child == NONE; child++)
	{
		if (children[child].widget_tag.index == work->list_tag)
			work->list_child = child;
	}
	if (work->list_child == NONE || work->list->type != _widget_type_column_list ||
		work->list->child_widgets.count > PATCH_MAXIMUM_ROWS || work->list->child_widgets.count < 1)
	{
		patch_fail(work, patch->file, patch->line, "the screen has no column list (of 1 to 64 rows)", patch->list);
		goto done;
	}
	work->list_x = children[work->list_child].horizontal_offset;
	work->list_y = children[work->list_child].vertical_offset;
	/* (the game's malloc, which takes no 0) */
	work->screen_y = malloc((work->screen->child_widgets.count + 1) * sizeof(*work->screen_y));
	if (!work->screen_y)
		goto done;
	work->footer = patch->has_footer ? (short)patch->footer : PATCH_FOOTER_DEFAULT;
	for (child = 0; child < work->screen->child_widgets.count; child++)
	{
		work->screen_y[child] = children[child].vertical_offset;
		if (!patch->has_footer)
		{
			long tag = children[child].widget_tag.index;
			struct ui_widget_definition const *definition;

			if (tag == NONE)
				continue;
			definition = tag_get(UI_WIDGET_DEFINITION_TAG, tag);
			if (tag_name_ends(tag, "\\a_butn"))
			{
				long top = definition->bounds.y0 + children[child].vertical_offset;

				if (top < work->footer)
					work->footer = (short)top;
			}
			else if (definition->type == _widget_type_container)
			{
				struct ui_widget_child_reference const *parts = definition->child_widgets.address;

				/* The Xbox's button_key and button_key_options keep the legend one level down. */
				for (long part = 0; part < definition->child_widgets.count; part++)
				{
					if (parts[part].widget_tag.index != NONE && tag_name_ends(parts[part].widget_tag.index, "\\a_butn"))
					{
						struct ui_widget_definition const *button = tag_get(UI_WIDGET_DEFINITION_TAG, parts[part].widget_tag.index);
						long top = children[child].vertical_offset + parts[part].vertical_offset + button->bounds.y0;

						if (top < work->footer)
							work->footer = (short)top;
					}
				}
			}
		}
	}
	/* the rows, each with its own number */
	work->count = work->list->child_widgets.count;
	memcpy(work->rows, work->list->child_widgets.address, work->count * sizeof(*work->rows));
	work->right = -32768;
	for (row = 0; row < work->count; row++)
	{
		short right;

		if (work->rows[row].widget_tag.index == NONE)
		{
			patch_fail(work, patch->file, patch->line, "the list has a row of no widget:", patch->list);
			goto done;
		}
		work->definitions[row] = tag_get(UI_WIDGET_DEFINITION_TAG, work->rows[row].widget_tag.index);
		work->map_tags[row] = work->rows[row].widget_tag.index;
		work->descriptions[row] = (short)row;
		work->help_lines[row] = help_line;
		work->help_lengths[row] = patch_row_help_count(work->definitions[row]);
		help_line = (short)(help_line + work->help_lengths[row]);
		right = (short)(work->list_x + work->definitions[row]->bounds.x1 + work->rows[row].horizontal_offset);
		if (right > work->right)
			work->right = right;
	}
	for (row = patch->first_row; row < patch->first_row + patch->row_count; row++)
	{
		struct halo_menu_patch_row const *source = &menus->patch_rows[row];
		boolean done = source->kind == HALO_MENU_PATCH_ROW ? patch_row_add(work, source) :
			source->kind == HALO_MENU_PATCH_REMOVE ? patch_row_remove(work, source) :
			source->kind == HALO_MENU_PATCH_DISABLE ? patch_row_disable(work, source) :
			patch_row_replace(work, source);

		if (!done)
			goto done;
	}
	if (patch->rows && !patch_rows_tall(work))
		goto done;
	/* (the rows above the footer) */
	for (row = 0, bottom = -32768; row < work->count; row++)
	{
		long row_bottom = patch_row_y(work, row) + (work->tall_definitions[row] ? MENU_COMFORTABLE_PITCH :
			work->definitions[row]->bounds.y1 - work->definitions[row]->bounds.y0);

		if (row_bottom > bottom)
			bottom = row_bottom;
	}
	if (bottom > work->footer)
	{
		char detail[32];

		snprintf(detail, sizeof(detail), "%ld > %d", bottom, work->footer);
		patch_fail(work, patch->file, patch->line, "the rows pass the footer:", detail);
		/* (the generator's tests lay every patch out and fail on this, so it means a patch table that was not
		checked: a development build stops at it, naming the list; a release leaves the list the map's, as logged) */
		if (host_development_hooks())
			match_vhalt("menu_tags.c", __LINE__, (char *)patch->list);
		goto done;
	}
	/* (a row that names an alternate this patch never removed would show another row's panel) */
	for (row = 0; row < work->count; row++)
	{
		if (work->alternate_names[row] && patch_alternate_description(work, row) == NONE)
		{
			patch_fail(work, patch->file, patch->line, "alternate names a row this patch did not remove:",
				work->alternate_names[row]);
			if (host_development_hooks())
				match_vhalt("menu_tags.c", __LINE__, (char *)patch->list);
			goto done;
		}
	}
	/* written: the rows' tags first, which the list names */
	if ((work->added_count && !patch_panel_write(work)) || (work->help_count && !patch_help_write(work)))
	{
		patch_fail(work, patch->file, patch->line, "out of memory for the description of", patch->list);
		goto done;
	}
	grown = allocate(work->count * sizeof(*grown));
	{
		struct menu_patch_index *indices = realloc(menu_tags.patch_indices,
			(menu_tags.patch_index_count + work->count) * sizeof(*indices));

		if (!grown || !indices)
		{
			if (indices)
				menu_tags.patch_indices = indices;
			patch_fail(work, patch->file, patch->line, "out of memory for", patch->list);
			goto done;
		}
		menu_tags.patch_indices = indices;
	}
	for (made = 0; made < work->made_count; made++)
	{
		char name[48];

		/* (pc\patch\<name>) */
		snprintf(name, sizeof(name), "patch/%s", work->made_names[made]);
		instance_set(instances, UNICODE_STRING_LIST_TAG, work->made_texts[made], name, " text",
			string_list_build(&work->made_strings[made], 1));
		instance_set(instances, UI_WIDGET_DEFINITION_TAG, work->made_widgets[made], name, "",
			work->made_definitions[made]);
	}
	memcpy(grown, work->rows, work->count * sizeof(*grown));
	work->list->child_widgets.address = grown;
	work->list->child_widgets.count = work->count;
	if (patch->rows)
		patch_rows_tall_write(work);
	/* standard tall rows keep the standard value column: as wide as the list's widest value, so a switch, a
	dropdown or a slider has the room the menus' own rows give it, whatever width the map gave each spinner */
	if (patch->rows)
		option_columns_fit(work->list, patch->list);
	/* (the list draws within its bounds) */
	if (bottom - work->list_y > work->list->bounds.y1)
		work->list->bounds.y1 = (short)(bottom - work->list_y);
	for (child = 0; child < work->screen->child_widgets.count; child++)
		children[child].vertical_offset = work->screen_y[child];
	for (row = 0; row < work->count; row++)
	{
		struct menu_patch_index *index = &menu_tags.patch_indices[menu_tags.patch_index_count++];

		index->list_tag = work->list_tag;
		index->row_tag = work->rows[row].widget_tag.index;
		index->description = work->descriptions[row];
		index->alternate = patch_alternate_description(work, row);
		index->help = work->help_lines[row];
		index->help_length = work->help_lengths[row];
	}
	platform_log("menus: %s: %ld rows patched (%ld made)", patch->list, work->count, work->made_count);

done:
	/* (the game's free, which takes no NULL) */
	if (work->screen_y)
		free(work->screen_y);
	free(work);
}

/* the patch table's tags: a widget and its text for each <row> and
<replace> (none for a <remove>) */
static long patch_tag_count(struct halo_menus const *menus)
{
	long row, count = 0;

	for (row = 0; row < menus->patch_row_count; row++)
		count += menus->patch_rows[row].kind == HALO_MENU_PATCH_REMOVE ||
			menus->patch_rows[row].kind == HALO_MENU_PATCH_DISABLE || menus->patch_rows[row].widget ? 0 : 2;
	return count;
}

/* ui_widget.c's: how wide a UTF-16 string is drawn in a font (the game's
own measure, with its glyphs' overhang) */
short ui_widget_port_font_text_width(long font_index, void const *text);

/* the space a settings spinner keeps between its text and each arrow, which also keeps a centered value
clear of the touch dropdown's chevron (menu_geometry.h) */
#define OPTION_VALUE_MARGIN MENU_VALUE_MARGIN
#define OPTION_VALUE_MINIMUM_WIDTH MENU_VALUE_MINIMUM_WIDTH
#define OPTION_MAX(a, b) ((a) > (b) ? (a) : (b))

/* the setting a widget is bound to (setting_add), or NULL: a plain search, so it can be asked while the menus are built
and every frame, without the display-rate refresh pc_menu_setting_get makes */
static struct pc_menu_setting *setting_for_definition(long definition_index)
{
	long index;

	for (index = 0; index < menu_tags.setting_count; index++)
	{
		if (menu_tags.settings[index].definition_index == definition_index)
			return &menu_tags.settings[index];
	}
	return NULL;
}

boolean pc_menu_definition_is_setting(long definition_index)
{
	return setting_for_definition(definition_index) != NULL;
}

/* the deepest a screen's widgets nest (a screen, its list, a row, a spinner, its arrows: well under this) */
#define MENU_TREE_DEPTH 12

/* whether the widget or one under it edits the profile being edited: a row bound to one of the profile's settings
("profile.*", setting_add), or a widget its XML declares edits_profile="true" (the keyboard's bindings screen, whose
rows are not settings) */
static boolean menu_definition_edits_profile(long definition_index, int depth)
{
	struct ui_widget_definition const *definition;
	struct ui_widget_child_reference const *children;
	struct pc_menu_setting const *setting;
	long index;

	if (definition_index == NONE || depth > MENU_TREE_DEPTH)
		return FALSE;
	setting = setting_for_definition(definition_index);
	if (setting && !strncmp(setting->setting, "profile.", 8))
		return TRUE;
	if (pc_menu_meta(definition_index)->edits_profile)
		return TRUE;
	definition = tag_get(UI_WIDGET_DEFINITION_TAG, definition_index);
	if (!definition)
		return FALSE;
	children = definition->child_widgets.address;
	for (index = 0; index < definition->child_widgets.count; index++)
	{
		if (menu_definition_edits_profile(children[index].widget_tag.index, depth + 1))
			return TRUE;
	}
	return FALSE;
}

boolean pc_menu_screen_edits_profile(long tag_index)
{
	return menu_definition_edits_profile(tag_index, 0);
}

/* a settings list's value column (each row's spinner) as wide as the
widest value of any of its rows, measured in its font, and the same for
every row; the column keeps its right edge, so the spinners and their
arrows stay where the rows' ends are and the labels keep the rest. Values
set here and nowhere else (the display's rate, its resolutions) are in the
spinners' lists by now, so they are measured too. */
static void option_columns_fit(struct ui_widget_definition const *list, char const *name)
{
	struct ui_widget_child_reference const *rows = list->child_widgets.address;
	struct ui_widget_definition *spinners[64];
	struct ui_widget_child_reference *places[64];
	/* (HARDCORE, drawn where a replaced setting's spinner is: it takes the spinner's place and width) */
	struct ui_widget_definition *shown[64];
	struct ui_widget_child_reference *shown_places[64];
	long shown_spinner[64], shown_count = 0;
	short widest = 0, right = 0, labels = 0, x;
	long row, count = 0;

	for (row = 0; row < list->child_widgets.count && count < NUMBEROF(spinners); row++)
	{
		struct ui_widget_definition *definition;
		struct ui_widget_child_reference *pieces;
		long piece;

		/* (any row: one with no spinner only tells how far its label reaches) */
		if (rows[row].widget_tag.index == NONE)
			continue;
		definition = tag_get(UI_WIDGET_DEFINITION_TAG, rows[row].widget_tag.index);
		pieces = definition->child_widgets.address;
		for (piece = 0; piece < definition->child_widgets.count && count < NUMBEROF(spinners); piece++)
		{
			struct ui_widget_definition *part = pieces[piece].widget_tag.index == NONE ? NULL :
				tag_get(UI_WIDGET_DEFINITION_TAG, pieces[piece].widget_tag.index);
			struct string_list const *strings;
			long index;

			/* (HARDCORE, shown in a replaced setting's spinner's place: menu_functions.c's graphics_rows_show) */
			if (strstr(pieces[piece].name, "_replaced"))
			{
				if (part && count > 0 && shown_count < 64)
				{
					shown[shown_count] = part;
					shown_places[shown_count] = &pieces[piece];
					shown_spinner[shown_count++] = count - 1;
				}
				continue;
			}
			if (!part || part->text_font.index == NONE || part->text_label_string_list.index == NONE)
				continue;
			strings = tag_get(UNICODE_STRING_LIST_TAG, part->text_label_string_list.index);
			if (part->type == _widget_type_text_box && part->string_list_index >= 0 &&
				part->string_list_index < strings->strings.count)
			{
				/* (the label: how far it reaches) */
				struct string_list_entry const *entries = strings->strings.address;
				short reach = (short)(pieces[piece].horizontal_offset + part->horizontal_offset +
					ui_widget_port_font_text_width(part->text_font.index, entries[part->string_list_index].string.address));

				labels = OPTION_MAX(labels, reach);
			}
			/* (a spinner's values, or the state word of a row that opens a screen of its own: a text of a setting
			takes part in the value column the same way, so the two line up) */
			if (!((part->type == _widget_type_spinner_list && !part->child_widgets.count) ||
				(part->type == _widget_type_text_box && pc_menu_definition_is_setting(pieces[piece].widget_tag.index))))
				continue;
			for (index = 0; index < strings->strings.count; index++)
			{
				struct string_list_entry const *entries = strings->strings.address;

				widest = OPTION_MAX(widest, ui_widget_port_font_text_width(part->text_font.index, entries[index].string.address));
				if (entries[index].string.address == display_rate_unicode)
				{
					/* (the display's rate, at its widest: three digits) */
					unsigned short widest_rate[32];

					halo_menus_utf16("DISPLAY (888 HZ)", widest_rate, NUMBEROF(widest_rate));
					widest = OPTION_MAX(widest, ui_widget_port_font_text_width(part->text_font.index, widest_rate));
				}
			}
			right = OPTION_MAX(right, (short)(pieces[piece].horizontal_offset + part->bounds.x1));
			spinners[count] = part;
			places[count++] = &pieces[piece];
		}
	}
	if (!count)
		return;
	widest = OPTION_MAX((short)(widest + 2 * OPTION_VALUE_MARGIN), (short)OPTION_VALUE_MINIMUM_WIDTH);
	for (row = 0; row < count; row++)
	{
		short left = spinners[row]->bounds.x0;

		spinners[row]->bounds.x1 = (short)(left + widest);
		spinners[row]->list_footer_bounds.x0 = (short)(left + widest + 3);
		spinners[row]->list_footer_bounds.x1 = (short)(left + widest + 9);
		places[row]->horizontal_offset = (short)(right - left - widest);
	}
	for (row = 0; row < shown_count; row++)
	{
		shown[row]->bounds.x1 = spinners[shown_spinner[row]]->bounds.x1;
		shown_places[row]->horizontal_offset = places[shown_spinner[row]]->horizontal_offset;
	}
	x = (short)(right - widest);
	/* (the left arrow is 6 wide, before the spinner) */
	if (labels + 6 > x - 6)
		platform_log("menus: %s: its longest label reaches %d, past its values at %d", name, labels, x);
}

void menu_tags_loaded(
	char const *map_name)
{
	struct halo_menus const *menus;
	struct cache_file_tag_instance *instances;
	long widget_count, own_lists = 0, total, index;
	/* (the Xbox look's patches of ui.map's lists) */
	boolean patching;

	boolean game_map = strcmp(map_name, "ui") != 0;

	/* (ui.map, and a multiplayer map: its pause menu's SETTINGS) */
	if (game_map && tag_loaded('Soul', MULTIPLAYER_COLLECTION) == NONE)
	{
		backs_note_only();
		return;
	}
	menus = halo_menus_load();
	if (!menus)
		return;
	memset(&build, 0, sizeof(build));
	build.menus = menus;
	build.game_map = game_map;
	patching = !game_map && menus->patch_count;
	widget_count = menus->widget_count;
	build.widget_tags = malloc((widget_count + 1) * sizeof(long));
	build.text_tags = malloc((widget_count + 1) * sizeof(long));
	build.spinner_tags = malloc((widget_count + 1) * sizeof(long));
	build.bitmap_tags = malloc((menus->bitmap_count + 1) * sizeof(long));
	build.strings_tags = malloc((menus->string_list_count + 1) * sizeof(long));
	if (!build.widget_tags || !build.text_tags || !build.spinner_tags || !build.bitmap_tags || !build.strings_tags)
		goto failed;
	for (index = 0; index < widget_count; index++)
	{
		own_lists += (menus->widgets[index].text != NULL) + (menus->widgets[index].strings != NULL);
		/* (names are unique) */
		if (widget_named(menus->widgets[index].name) != index)
			problem(menus->widgets[index].file, menus->widgets[index].line, "two widgets are named",
				menus->widgets[index].name);
	}
	total = widget_count + own_lists + menus->string_list_count + menus->bitmap_count +
		(game_map ? PAUSE_PATCH_TAGS : 0) + (patching ? patch_tag_count(menus) : 0);
	build.total = total;
	instances = build.failed ? NULL : instances_grow(total, &build.first_index, &build.first_salt);
	if (!instances)
		goto failed;
	/* each new tag's index */
	for (index = 0; index < widget_count; index++)
	{
		build.widget_tags[index] = next_tag();
		build.text_tags[index] = menus->widgets[index].text ? next_tag() : NONE;
		build.spinner_tags[index] = menus->widgets[index].strings ? next_tag() : NONE;
	}
	for (index = 0; index < menus->string_list_count; index++)
		build.strings_tags[index] = next_tag();
	for (index = 0; index < menus->bitmap_count; index++)
		build.bitmap_tags[index] = next_tag();
	/* the tags: the bitmaps and strings first, which the widgets name; the
	widgets' names in the table before any is built, which they find there */
	for (index = 0; index < menus->bitmap_count && !build.failed; index++)
	{
		instance_set(instances, BITMAP_GROUP_TAG, build.bitmap_tags[index], menus->bitmaps[index].name, "",
			bitmap_build(&menus->bitmaps[index], build.bitmap_tags[index]));
	}
	for (index = 0; index < menus->string_list_count && !build.failed; index++)
	{
		struct halo_menu_strings const *list = &menus->string_lists[index];

		instance_set(instances, UNICODE_STRING_LIST_TAG, build.strings_tags[index], list->name, "",
			string_list_build(menus->strings + list->first, list->count));
	}
	for (index = 0; index < widget_count && !build.failed; index++)
	{
		struct halo_menu_widget const *widget = &menus->widgets[index];

		if (widget->text)
		{
			instance_set(instances, UNICODE_STRING_LIST_TAG, build.text_tags[index], widget->name, " text",
				string_list_build(&widget->text, 1));
		}
		if (widget->strings)
		{
			char const *pieces[MAXIMUM_STRINGS];
			long count = spinner_split(widget, FALSE, pieces);
			struct string_list *list = string_list_build(pieces, count);

			/* (DISPLAY names the display's rate where it is known, and follows
			the window to another display: its entry is the label's buffer,
			which option_columns_fit measures at its widest) */
			if (widget->setting && !strcmp(widget->setting, "display.frame_rate") && count > 0 && !build.failed &&
				(pc_menu_display_rate_refresh() > 0 ||
					halo_menus_utf16(pieces[0], display_rate_unicode, NUMBEROF(display_rate_unicode)) >= 0))
			{
				struct string_list_entry *entries = list->strings.address;

				entries[0].string.address = display_rate_unicode;
				entries[0].string.size = sizeof(display_rate_unicode);
			}
			instance_set(instances, UNICODE_STRING_LIST_TAG, build.spinner_tags[index], widget->name, " strings", list);
		}
		instance_set(instances, UI_WIDGET_DEFINITION_TAG, build.widget_tags[index], widget->name, "", NULL);
	}
	if (build.failed)
		goto failed;
	/* (pause_patch's and the patches', until they make them: nothing a name
	finds) */
	for (index = build.first_index + build.next; index < build.first_index + total; index++)
	{
		instances[index].group_tag = NONE;
		instances[index].tag_index = NONE;
		instances[index].name = "";
	}
	cache_files_set_tag_instances(instances, build.first_index + total);
	for (index = 0; index < widget_count && !build.failed; index++)
		instances[DATUM_INDEX_TO_ABSOLUTE_INDEX(build.widget_tags[index])].base_address = widget_build(index);
	titles_note();
	backs_note(menus, TRUE);
	if (build.failed)
		goto failed;
	for (index = 0; index < widget_count; index++)
	{
		if (menus->widgets[index].row_pitch)
			option_columns_fit(instances[DATUM_INDEX_TO_ABSOLUTE_INDEX(build.widget_tags[index])].base_address,
				menus->widgets[index].name);
	}
	if (game_map)
	{
		pause_patch(instances);
	}
	else
	{
		/* (the root is the map's own main menu) */
		patch_remote_legends();
		for (index = 0; patching && index < menus->patch_count && !build.failed; index++)
			patch_apply(instances, &menus->patches[index]);
	}
	if (build.failed)
		goto failed;
	/* (the tags made: a patch not made used fewer than were counted) */
	if (build.next > total)
	{
		platform_log("menus: %ld tags made, %ld counted", build.next, total);
		goto failed;
	}
	cache_files_set_tag_instances(instances, build.first_index + build.next);
	menu_pictures_pending = !game_map;
	menu_tags.loaded = TRUE;
	platform_log("menus: %ld widgets, %ld string lists and %ld bitmaps added to the map's %ld tags",
		widget_count, own_lists + menus->string_list_count, menus->bitmap_count, build.first_index);
	goto done;

failed:
	platform_log("menus: not added; using the game's own menus");
	menu_tags_release();
	backs_note_only();

done:
	free(build.widget_tags);
	free(build.text_tags);
	free(build.spinner_tags);
	free(build.strings_tags);
	free(build.bitmap_tags);
	memset(&build, 0, sizeof(build));
}

void menu_tags_unloaded(
	void)
{
	if (menu_tags.loaded || menu_tags.block_count || menu_tags.meta_count)
		menu_tags_release();
}

/* A launch that never reaches the main menu (an init.txt map, a join link's map) would leave a game map's menus without
the pictures only a main-menu pass saves (pc_menu_art_extract). main_menu_art_warm (main.c) loads ui.map once at
startup for it; this says whether to. A warm that could not save a picture leaves a note naming it and the ui.map it
tried (IDENTITY: its build and size), so that picture is not retried at every launch, a different missing picture
still warms, and a re-imported ui.map tries again. */
#define WARM_FAILED_NOTE "cache/xbox/v1/ui-warm-failed.key"
#define WARM_FAILED_HEADING "ui warm failed in ui.map "

static boolean warm_failure_recorded(
	char const *identity,
	char const *cache)
{
	char note[1024], heading[128], line[300];
	size_t count = halo_menus_cache_read(WARM_FAILED_NOTE, note, sizeof(note) - 1);

	note[count] = 0;
	snprintf(heading, sizeof(heading), WARM_FAILED_HEADING "%s\n", identity);
	snprintf(line, sizeof(line), "\n%s\n", cache);
	return !strncmp(note, heading, strlen(heading)) && strstr(note + strlen(heading) - 1, line);
}

boolean menu_art_warm_wanted(
	char const *identity)
{
	struct halo_menus const *menus = halo_menus_load();
	long index;

	for (index = 0; menus && index < menus->frame_count; index++)
	{
		if (frame_wants_save(&menus->frames[index]) && !warm_failure_recorded(identity, menus->frames[index].cache))
		{
			platform_log("menus: " HOST_LOG_PRIVATE " is not saved; loading ui.map once to save the pictures", menus->frames[index].cache);
			return TRUE;
		}
	}
	return FALSE;
}

/* after the warm's extraction: each picture still wanting saving is logged and recorded, with the ui.map it was tried
against, so the next launch does not repeat the warm for it (a stale picture the warm could not refresh is recorded the
same way; the main-menu pass still saves that one) */
void menu_art_warm_finished(
	char const *identity)
{
	struct halo_menus const *menus = halo_menus_load();
	char note[1024];
	long index;
	int any = 0;

	snprintf(note, sizeof(note), WARM_FAILED_HEADING "%s\n", identity);
	for (index = 0; menus && index < menus->frame_count; index++)
		if (frame_wants_save(&menus->frames[index]))
		{
			size_t used = strlen(note);

			platform_log("menus: the warm could not save " HOST_LOG_PRIVATE, menus->frames[index].cache);
			if (used + strlen(menus->frames[index].cache) + 2 < sizeof(note))
				snprintf(note + used, sizeof(note) - used, "%s\n", menus->frames[index].cache);
			any = 1;
		}
	if (any)
	{
		/* (each path is on a line of its own, after the heading's: a leading newline is the heading's own) */
		halo_menus_cache_write_note(WARM_FAILED_NOTE, note);
	}
}

/* Saves queued ui.map pictures from process_ui_widgets, once per main-menu update, before texture resolution.
A picture that cannot be read is left out, and its menus draw without it. */
void pc_menu_art_extract(
	void)
{
	long index, count = extraction_count;

	extraction_count = 0;
	/* Register only the original pictures. Their records may arrive after ui.map first drew, and SVG replacements
	never enter this path. Keep the map's bitmap dimensions: the renderer samples the larger texture in that layout. */
#ifdef HALO_IOS
	if (menu_pictures_pending)
	{
		size_t picture;

		menu_pictures_pending = FALSE;
		for (picture = 0; picture < sizeof(menu_picture_upscaled_tags) / sizeof(menu_picture_upscaled_tags[0]); picture++)
		{
			long tag = tag_loaded(BITMAP_GROUP_TAG, menu_picture_upscaled_tags[picture]);
			struct bitmap_group *group = tag != NONE ? bitmap_group_get(tag) : NULL;
			long frame;

			for (frame = 0; group && frame < group->bitmaps.count; frame++)
			{
				struct bitmap_data *bitmap = (struct bitmap_data *)group->bitmaps.address + frame;
				void *hardware = _texture_cache_bitmap_get_hardware_format(bitmap, TRUE, TRUE);

				halo_menus_picture_register(hardware);
			}
		}
	}
#endif
	for (index = 0; index < count; index++)
	{
		void *hardware_format = _texture_cache_bitmap_get_hardware_format(extractions[index].bitmap, TRUE, TRUE);

		platform_log(halo_menus_art_extract(hardware_format, extractions[index].path) ?
			"menus: saved the picture " HOST_LOG_PRIVATE : "menus: could not save the picture " HOST_LOG_PRIVATE, extractions[index].path);
	}
}

/* Replacing pointers in the tag's string entries is safe here: a screen that
is already drawn keeps its instance until this transition. Reuse two buffers. */
static void menu_profile_description(int keyboard)
{
	static unsigned short text[2][2][256];
	static long sizes[2][2];
	static char const *const prefixes[] = { "Rename this profile", "Rename this gametype" };
	static char const *const captions[][2] = {
		{ "Rename this profile using\\nthe virtual keyboard.\\n\\nCurrent Profile:",
		  "Rename this profile with your\\nkeyboard.\\n\\nCurrent Profile:" },
		{ "Rename this gametype using\\nthe virtual keyboard.\\n\\nThis gametype:",
		  "Rename this gametype with\\nyour keyboard.\\n\\nThis gametype:" },
	};
	long count, index, kind, variant;
	struct cache_file_tag_instance *instances = cache_files_tag_instances(&count);
	if (!sizes[0][0])
		for (kind = 0; kind < 2; kind++)
			for (variant = 0; variant < 2; variant++)
				sizes[kind][variant] = halo_menus_utf16(captions[kind][variant], text[kind][variant], 256) * 2;
	for (index = 0; index < count; index++)
	{
		struct string_list *list;
		struct string_list_entry *entries;
		unsigned short *first;
		if (instances[index].group_tag != UNICODE_STRING_LIST_TAG || !instances[index].base_address) continue;
		list = instances[index].base_address;
		if (list->strings.count <= 0) continue;
		entries = list->strings.address;
		first = entries[0].string.address;
		for (kind = 0; kind < 2; kind++)
		{
			char const *prefix = prefixes[kind];
			long letter;
			if (!first || entries[0].string.size < (long)strlen(prefix) * 2) continue;
			for (letter = 0; prefix[letter] && first[letter] == (unsigned short)prefix[letter]; letter++) {}
			if (prefix[letter]) continue;
			entries[0].string.address = text[kind][keyboard != 0];
			entries[0].string.size = sizes[kind][keyboard != 0];
			break;
		}
	}
}

static boolean menu_delete_from_select;

boolean pc_menu_delete_from_select(void)
{
	return menu_delete_from_select;
}

static boolean menu_hub_open;

/* a settings screen: the hub and its pages (pc\\xbox\\settings\\...). Its profile rows read and save the profile
being edited, which opening it begins (menu_settings_screen_opened); tools/test_settings_rows_persist.py checks that
every screen showing a profile row is one, or is listed there with what begins its editing. */
static boolean menu_screen_is_settings(char const *name)
{
	static char const settings[] = PC_MENU_TAG_PREFIX "xbox\\settings\\";

	return !strncmp(name, settings, sizeof(settings) - 1);
}

/* the screens the hub reaches and BACK returns to: its settings pages (pc\\xbox\\settings\\...), the profile screens
(picker, edit, name and color edits) and the error and confirm screens they raise (the delete modal's CANCEL) */
static boolean menu_screen_in_hub_flow(char const *name)
{
	static char const profiles[] = "ui\\shell\\main_menu\\settings_select\\player_setup\\";
	static char const errors[] = "ui\\shell\\error\\";
	static char const xbox_errors[] = "pc\\xbox\\error\\";

	return menu_screen_is_settings(name) || !strncmp(name, profiles, sizeof(profiles) - 1) ||
		!strncmp(name, errors, sizeof(errors) - 1) || !strncmp(name, xbox_errors, sizeof(xbox_errors) - 1);
}

/* a settings screen is shown with a profile being edited, read fresh from its file: its profile rows read and save
that profile (menu_functions.c's pc_menu_profile_edit_begin). With no profile, a screen that edits one asks for a
new profile's name and opens once it is given, FALSE here (menu_edit_begin.h); the others open, their rows being
the device's */
static boolean menu_settings_screen_opened(long tag_index, char const *name)
{
	if (!menu_screen_is_settings(name) || pc_menu_profile_edit_begin(TRUE))
		return TRUE;
	if (pc_menu_screen_edits_profile(tag_index))
	{
		if (!pc_menu_profile_prompt_begin(name))
			platform_log("menus: %s edits the profile and the name of a new one could not be asked", name);
		return FALSE;
	}
	platform_log("menus: settings opened with no profile to edit");
	return TRUE;
}

long pc_menu_screen_open(long tag_index, char const *requested_name, boolean root)
{
	boolean from_hub;
	extern int platform_menu_keyboard(void);
	char const *name, *target;
	long replacement;
	if (!menu_tags.loaded) return tag_index;
	/* Split-pane originals may be absent from ui.map during screenshots. */
	name = tag_index == NONE ? requested_name : tag_get_name(tag_index);
	if (!name) return tag_index;
	/* Profile creation embeds its warning rather than opening a new screen. */
	if (!root && strcmp(name, "ui\\shell\\error\\warning_creating_player_profile_screen") &&
		strcmp(name, "ui\\shell\\error\\warning_saving_file_screen"))
		return tag_index;
	if (root && (strstr(name, "\\confirm_delete_profile_modal_fullscreen") ||
		strstr(name, "\\confirm_delete_gametype_modal_fullscreen")))
		menu_delete_from_select = !strcmp(name, "ui\\shell\\error\\confirm_delete_profile_modal_fullscreen");
	if (root)
	{
		menu_profile_description(platform_menu_keyboard());
		/* (a name asked for a screen that edits the profile is answered before any other screen opens: one that
		does opens on its own) */
		pc_menu_profile_prompt_end();
	}
	/* The hub's PROFILES row opens the profile picker, and choosing a profile there opens the edit screen: both are always-redirects to the hub from the main menu, so while the hub flow is up (the hub, the picker and the edit screen opened from it, and back through them) they open as themselves. Any other root screen ends the flow. */
	from_hub = menu_hub_open;
	menu_hub_open = FALSE;
	target = menu_screen_equivalent(name);
	/* A map picker wrapper opens the shared Map screen: the entry (which screen follows SELECT MAP) is the wrapper's
	own, from menu_equivalence.h, never guessed from game state on the Map screen. */
	{
		extern void ui_widget_port_map_list_declare(int entry);
		int map_entry = menu_screen_map_entry(name);
		if (map_entry >= 0)
			ui_widget_port_map_list_declare(map_entry);
	}
	if (target && !strcmp(target, "pc\\xbox\\settings\\settings_screen"))
	{
		if (from_hub && strcmp(name, target))
		{
			menu_hub_open = TRUE;
			return tag_index;
		}
		menu_hub_open = TRUE;
	}
	if (!strcmp(name, "pc\\xbox\\settings\\settings_screen"))
		menu_hub_open = TRUE;
	/* BACK reopens the screen below by name (the widget stack keeps no instance), so the flow has to outlast every
	screen the hub reaches: a settings page opened from the profile's page is part of it, or BACK from that page would
	open the profile's page as a root screen again and the always-redirect above would send it to the hub. The flow
	ends with a screen outside the hub's own (the main menu and the rest). */
	if (from_hub && menu_screen_in_hub_flow(name))
		menu_hub_open = TRUE;
	if (!target)
		return menu_settings_screen_opened(tag_index, name) ? tag_index : NONE;
	replacement = tag_loaded(UI_WIDGET_DEFINITION_TAG, target);
	if (replacement == NONE) return tag_index;
	platform_log("menus: screen %s -> %s", name, target);
	return menu_settings_screen_opened(replacement, target) ? replacement : NONE;
}

/* debug.menu_error is a runtime switch like debug.menu_open: the game code is one guest build for every package, so it cannot be compiled out. */
static int menu_error_code, menu_error_modal, menu_error_size;
static boolean menu_error_pending, menu_error_active, menu_error_used;

char const *pc_menu_debug_error_variant(char const *name, boolean modal)
{
	if (menu_error_active && menu_error_size == 1)
		return modal ? "ui\\shell\\error\\error_modal_halfscreen" : "ui\\shell\\error\\error_nonmodal_halfscreen";
	if (menu_error_active && menu_error_size == 2)
		return modal ? "ui\\shell\\error\\error_modal_qtrscreen" : "ui\\shell\\error\\error_nonmodal_qtrscreen";
	return name;
}

void pc_menu_debug_error_ready(void)
{
	if (menu_error_pending)
	{
		extern void display_error(short code, short player, boolean modal, boolean pause);
		extern void display_error_abort_to_dashboard(short code, boolean optional);
		menu_error_pending = FALSE;
		menu_error_active = TRUE;
		platform_log("menus: debug.menu_error firing code %d size %d", menu_error_code, menu_error_size);
		if (menu_error_size == 3)
			display_error_abort_to_dashboard((short)menu_error_code, (boolean)menu_error_modal);
		else
			display_error((short)menu_error_code, NONE, (boolean)menu_error_modal, FALSE);
		menu_error_active = FALSE;
	}
}

static void menu_debug_error_schedule(void)
{
	char const *value = config_string("debug.menu_error");
	char size[8], extra;
	int code, modal;
	if (menu_error_used || !*value)
		return;
	menu_error_used = TRUE;
	if (sscanf(value, "%d,%d,%7s%c", &code, &modal, size, &extra) != 3 ||
		code < 0 || code >= 40 || (modal != 0 && modal != 1) ||
		(strcmp(size, "full") && strcmp(size, "half") && strcmp(size, "qtr") && strcmp(size, "abort")))
	{
		platform_log("menus: invalid debug.menu_error (expected code,0|1,full|half|qtr|abort)");
		return;
	}
	menu_error_code = code;
	menu_error_modal = modal;
	menu_error_size = !strcmp(size, "half") ? 1 : !strcmp(size, "qtr") ? 2 : !strcmp(size, "abort") ? 3 : 0;
	menu_error_pending = TRUE;
}

/* a debug screen to see (debug.menu_open, debug.menu_sequence): an XML
screen by its name, main_menu/settings_select/..., with a profile being
edited for the settings' screens; or a widget of the map's by its path, with
its backslashes, which the game loads itself, with the player's profile being
edited, or the first gametype for the gametype editors. The widget's name,
in a buffer the next call reuses, or NULL when there is none. */
char const *pc_menu_debug_screen_name(
	char const *open)
{
	static char name[300];

	if (strchr(open, '\\'))
	{
		snprintf(name, sizeof(name), "%s", open);
		if (strstr(name, "\\playlist_edit\\"))
			pc_menu_gametype_edit_begin();
		else
			pc_menu_profile_edit_begin(FALSE);
		platform_log("menus: debug screen: the map's %s", name);
		return name;
	}
	if (menu_tags.loaded && build.menus == NULL)
	{
		long index;

		snprintf(name, sizeof(name), "%s%s", PC_MENU_TAG_PREFIX, open);
		for (index = 0; name[index]; index++)
		{
			if (name[index] == '/')
				name[index] = '\\';
		}
		if (tag_loaded(UI_WIDGET_DEFINITION_TAG, name) != NONE)
		{
			pc_menu_profile_edit_begin(FALSE);
			return name;
		}
	}
	platform_log("menus: debug screen: there is no widget named %s", open);
	return NULL;
}

char const *pc_menus_root_name(
	void)
{
	char const *open = config_string("debug.menu_open");

	menu_debug_error_schedule();

	if (*open)
	{
		char const *name = pc_menu_debug_screen_name(open);

		if (name)
			return name;
	}
	return "ui\\shell\\main_menu\\main_menu";
}

/* whether the list is one a patch changed (the patch table), and then the
row's description's number: the number it had among the map's rows, a
patch row's own, or NONE (none: its description stays as it was) */
boolean pc_menu_patch_list_index(
	long list_tag,
	long row_tag,
	short *description)
{
	long index;
	boolean patched = FALSE;

	*description = NONE;
	for (index = 0; menu_tags.loaded && list_tag != NONE && index < menu_tags.patch_index_count; index++)
	{
		if (menu_tags.patch_indices[index].list_tag != list_tag)
			continue;
		patched = TRUE;
		if (row_tag != NONE && menu_tags.patch_indices[index].row_tag == row_tag)
		{
			*description = menu_tags.patch_indices[index].description;
			break;
		}
	}
	return patched;
}

/* whether the list is one a patch changed, and then the row's first line in the list's
description text (NONE: the row has none) and its number of lines. A patch removes, moves and adds rows, so the
disc's way of counting the lines (each row's spinner's strings, in the rows' order) and
its rows each with a spinner no longer hold. */
boolean pc_menu_patch_row_help(
	long list_tag,
	long row_tag,
	short *help,
	short *length)
{
	long index;
	boolean patched = FALSE;

	*help = NONE;
	*length = 0;
	for (index = 0; menu_tags.loaded && list_tag != NONE && index < menu_tags.patch_index_count; index++)
	{
		if (menu_tags.patch_indices[index].list_tag != list_tag)
			continue;
		patched = TRUE;
		if (row_tag != NONE && menu_tags.patch_indices[index].row_tag == row_tag)
		{
			*help = menu_tags.patch_indices[index].help;
			*length = menu_tags.patch_indices[index].help_length;
			break;
		}
	}
	return patched;
}

/* the description a row of a list a patch changed shows while it is disabled (alternate=), NONE: it has none, and
keeps its own */
short pc_menu_patch_row_alternate_description(
	long list_tag,
	long row_tag)
{
	long index;

	for (index = 0; menu_tags.loaded && list_tag != NONE && row_tag != NONE && index < menu_tags.patch_index_count; index++)
	{
		if (menu_tags.patch_indices[index].list_tag == list_tag && menu_tags.patch_indices[index].row_tag == row_tag)
			return menu_tags.patch_indices[index].alternate;
	}
	return NONE;
}

boolean pc_menu_tag(
	long tag_index)
{
	return menu_tags.loaded && tag_index != NONE &&
		DATUM_INDEX_TO_ABSOLUTE_INDEX(tag_index) >= menu_tags.original_count;
}

/* how many rows of a menu file's column list show at once
(visible_rows=); 0: all of them (ui_widget.c scrolls the rest in) */
struct halo_menu_meta const *pc_menu_meta(
	long tag_index)
{
	static struct halo_menu_meta const nothing = { .tag_index = NONE, .title_strings = NONE, .chip_row = NONE };
	long index;

	/* (read while the tags are built too: a patch asks whether a row it shares is tall already) */
	for (index = 0; tag_index != NONE && index < menu_tags.meta_count; index++)
	{
		if (menu_tags.meta[index].tag_index == tag_index)
			return &menu_tags.meta[index];
	}
	return &nothing;
}
short pc_menu_list_window(
	long tag_index)
{
	return pc_menu_meta(tag_index)->visible_rows;
}

/* whether the widget is a standard tall row: its art is drawn MENU_COMFORTABLE_ROW_ART units tall in its
MENU_COMFORTABLE_PITCH tap band (ui_widget.c). Said by the menus' files (row="tall") and by the patches that make
a list's rows tall, never guessed from a name. */
boolean pc_menu_row_tall(
	long tag_index)
{
	return pc_menu_meta(tag_index)->tall;
}

/* where in its widget, and how large, a frame of ui.map's that a menu file
scales is drawn (<frame map=... width= height= x= y=>); FALSE for any other
bitmap, drawn as it is (ui_widget.c) */
boolean pc_menu_frame_placement(
	struct bitmap_data const *bitmap,
	short *x,
	short *y,
	short *width,
	short *height)
{
	long index;

	for (index = 0; index < menu_tags.placement_count; index++)
	{
		if (menu_tags.placements[index].bitmap == bitmap)
		{
			*x = menu_tags.placements[index].x;
			*y = menu_tags.placements[index].y;
			*width = menu_tags.placements[index].width;
			*height = menu_tags.placements[index].height;
			return TRUE;
		}
	}
	return FALSE;
}

char const *pc_menu_function_name(
	long function_index)
{
	return function_index >= 0 && function_index < (long)NUMBEROF(port_function_names) ?
		port_function_names[function_index] : NULL;
}

/* a widget definition's string_index (port settings help: its label's) */
short pc_menu_string_index(
	long definition_index)
{
	struct ui_widget_definition *definition = tag_get(UI_WIDGET_DEFINITION_TAG, definition_index);

	return definition ? definition->string_list_index : NONE;
}

/* a widget's own text as its menu file gives it (a chip's caption, which its screen's code sets in the chip's text
widgets); NULL for a widget with none */
wchar_t const *pc_menu_widget_text(
	long definition_index)
{
	struct ui_widget_definition *definition = definition_index == NONE ? NULL :
		tag_get(UI_WIDGET_DEFINITION_TAG, definition_index);

	struct string_list const *strings;

	if (!definition || definition->text_label_string_list.index == NONE || definition->string_list_index < 0)
		return NULL;
	strings = tag_get(UNICODE_STRING_LIST_TAG, definition->text_label_string_list.index);
	if (!strings || definition->string_list_index >= strings->strings.count)
		return NULL;
	return ((struct string_list_entry const *)strings->strings.address)[definition->string_list_index].string.address;
}

/* Named network transitions use the current input just like pc_menu_screen_open;
these map-select and pregame screens are not in the equivalence table. The disc's own pregame, ENLISTED PLAYERS, is
retired: pc_menu_screen_open's always-table (menu_equivalence.h) turns it into the lobby for every opener, so this
maps nothing. */
char const *pc_menus_screen(
	char const *name)
{
	return name;
}

char const *pc_menu_game_data_input_name(
	long function_index)
{
	return function_index >= 0 && function_index < (long)NUMBEROF(port_game_data_input_names) ?
		port_game_data_input_names[function_index] : NULL;
}

struct pc_menu_setting *pc_menu_setting_get(
	long definition_index)
{
	pc_menu_display_rate_refresh();
	return setting_for_definition(definition_index);
}
