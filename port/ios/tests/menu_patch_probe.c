/* The menus' patch table (port/linux/game/menu_tags.c, read by port/linux/src/menu_files.c): built by
tools/test_menu_patches.py for the Mac it runs on, with the game's headers stood in for by port/ios/tests/menu_patch
(MENU_TAGS_PROBE), and run against a small ui.map of its own: the multiplayer type, profile edit and main menu
screens as the Xbox's ui.map has them (bounds, offsets, descriptions), and a list for taking a row out.

The patch file below is read by the real reader, the patches made by the real code, and the tag table, the lists'
rows, the screens' children, the descriptions' strings and frames and pc_menu_patch_list_index checked after it.
argv[1]: "apple" (a keyboard, no Apple TV), "tvos" (the Apple TV, no keyboard) or "bad" (a malformed patch, which
fails the files). */

static int input_pad = 1, input_keyboard = 1;
int platform_menu_pad(void) { return input_pad; }
int platform_menu_keyboard(void) { return input_keyboard; }

#include "menu_tags.c"
#include "menu_files.h"
#include "halo_menu_frame.h"

#include <stdarg.h>
#include <sys/stat.h>

/* ---------- the patch file */

static char const patches_xml[] =
	"<menus>\n"
	/* the multiplayer type list: SYSTEM LINK replaced, INTERNET and DIRECT LINK after it */
	"<patch list=\"ui\\shell\\main_menu\\multiplayer_type_select\\multiplayer_type_select_list\"\n"
	"       screen=\"ui\\shell\\main_menu\\multiplayer_type_select\\multiplayer_type_select_screen\">\n"
	"  <replace child=\"ui\\shell\\main_menu\\multiplayer_type_select\\multiplayer_type_conn_item\"\n"
	"           name=\"multiplayer_type_join_lan\" text=\"SYSTEM LINK PLAY\" run=\"mp type set mode\"\n"
	"           open=\"ui\\shell\\main_menu\\multiplayer_type_select\\connected\\4way_start2join_screen\"/>\n"
	"  <row after=\"ui\\shell\\main_menu\\multiplayer_type_select\\multiplayer_type_conn_item\"\n"
	"       name=\"multiplayer_type_internet\" text=\"INTERNET\" run=\"mp type set mode\" open=\"xbox/test_screen\"\n"
	"       description=\"Browse and host games on the Internet.\" picture=\"3\"\n"
	"       disabled_when=\"internet_off\" alternate=\"multiplayer_type_internet_off\"/>\n"
	"  <row after=\"multiplayer_type_internet\" name=\"multiplayer_type_internet_off\" text=\"INTERNET\"\n"
	"       run=\"mp type set mode\" description=\"Internet play is off.\" picture=\"3\"/>\n"
	"  <remove child=\"multiplayer_type_internet_off\"/>\n"
	"  <row after=\"multiplayer_type_internet\" name=\"multiplayer_type_join_direct\" text=\"DIRECT LINK\"\n"
	"       run=\"mp type set mode\" open=\"xbox/test_screen\" description=\"Join a game by its code.\"\n"
	"       picture=\"png:pictures/port/blank__0.png\"/>\n"
	"  <row after=\"ui\\shell\\main_menu\\multiplayer_type_select\\multiplayer_type_split_item\"\n"
	"       name=\"multiplayer_type_split_need_pad\" text=\"SPLIT\" run=\"mp type set mode\"\n"
	"       description=\"Split screen on iPhone needs\\ncontrollers for extra players.\" picture=\"1\"/>\n"
	"  <remove child=\"multiplayer_type_split_need_pad\"/>\n"
	"  <disable child=\"ui\\shell\\main_menu\\multiplayer_type_select\\multiplayer_type_split_item\"\n"
	"           when=\"split_needs_controller\" alternate=\"multiplayer_type_split_need_pad\"/>\n"
	"</patch>\n"
	/* Insert settings and the Apple TV delete row before removing SAVE CHANGES. */
	"<patch list=\"ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_edit\\profile_edit_select_list\"\n"
	"       screen=\"ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_edit\\player_profile_edit_screen\">\n"
	"  <row before=\"ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_edit\\save_changes_profile_item\"\n"
	"       model=\"ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_edit\\color_profile_item\"\n"
	"       name=\"profile_item_video\" text=\"VIDEO\" open=\"xbox/test_screen\" description=\"Video.\" picture=\"1\"/>\n"
	"  <row after=\"profile_item_video\" name=\"profile_item_audio\" text=\"AUDIO\" open=\"xbox/test_screen\"\n"
	"       description=\"Audio.\" picture=\"2\"/>\n"
	"  <row after=\"profile_item_audio\" name=\"profile_item_network\" text=\"NETWORK\" open=\"xbox/test_screen\"\n"
	"       description=\"Network.\" picture=\"bitmap:xbox/test_picture\"/>\n"
	"  <row after=\"profile_item_network\" platform=\"keyboard\" name=\"profile_item_keyboard\" text=\"KEYBOARD\"\n"
	"       open=\"xbox/test_screen\" description=\"Keyboard.\" picture=\"4\"/>\n"
	"  <row after=\"ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_edit\\save_changes_profile_item\"\n"
	"       platform=\"tvos\" pitch=\"33\" name=\"profile_item_delete\" text=\"DELETE PROFILE\"\n"
	"       run=\"request del player profile\"\n"
	"       description=\"Delete.\" picture=\"0\"/>\n"
	"  <remove child=\"ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_edit\\save_changes_profile_item\"/>\n"
	"</patch>\n"
	/* a row out of the settings list: those after it move up, keeping their descriptions */
	"<patch list=\"ui\\shell\\settings\\settings_list\" screen=\"ui\\shell\\settings\\settings_screen\">\n"
	"  <remove child=\"ui\\shell\\settings\\settings_item_1\"/>\n"
	"</patch>\n"
	/* a row that is one of our widgets as it is: no tags of its own, no description; one that names no widget, or
	a map's, is not made */
	"<patch list=\"ui\\shell\\adopt\\adopt_list\" screen=\"ui\\shell\\adopt\\adopt_screen\">\n"
	"  <row after=\"ui\\shell\\adopt\\adopt_item_1\" name=\"adopted\" widget=\"xbox/test_row\" help=\"Help A|Help B\"/>\n"
	"</patch>\n"
	/* a row with a spinner out of an option list: the rows after it keep their own help lines */
	"<patch list=\"ui\\shell\\options\\options_list\" screen=\"ui\\shell\\options\\options_screen\""
	" rows=\"tall\" row_kind=\"option\" tall_art=\"xbox/test_picture\">\n"
	"  <remove child=\"ui\\shell\\options\\op_first\"/>\n"
	"</patch>\n"
	/* a picture list (text rows placed by their own bounds, the last after a gap) made tall in place */
	"<patch list=\"ui\\shell\\pictures\\picture_list\" screen=\"ui\\shell\\pictures\\picture_screen\""
	" footer=\"414\" rows=\"tall\" row_kind=\"picture\" tall_art=\"xbox/test_picture\" tall_top_art=\"xbox/test_cached\">\n"
	/* (copies of the map's rows: one in a row's place, one added after it) */
	"  <replace child=\"ui\\shell\\pictures\\picture_item_1\" name=\"picture_replaced\" text=\"R\" open=\"xbox/test_screen\"/>\n"
	"  <row after=\"picture_replaced\" name=\"picture_added\" text=\"A\" open=\"xbox/test_screen\"/>\n"
	"</patch>\n"
	"<patch list=\"ui\\shell\\adopt\\adopt_other_list\" screen=\"ui\\shell\\adopt\\adopt_screen\">\n"
	"  <row after=\"ui\\shell\\adopt\\adopt_other_item\" name=\"adopted_missing\" widget=\"xbox/no_such_screen\"/>\n"
	"</patch>\n"
	"<patch list=\"ui\\shell\\adopt\\adopt_map_list\" screen=\"ui\\shell\\adopt\\adopt_screen\">\n"
	"  <row after=\"ui\\shell\\adopt\\adopt_map_item\" name=\"adopted_map\" widget=\"ui\\shell\\settings\\settings_item_0\"/>\n"
	"</patch>\n"
	/* a row's own picture that there is none of: not made */
	"<patch list=\"ui\\shell\\adopt\\adopt_bitmap_list\" screen=\"ui\\shell\\adopt\\adopt_screen\">\n"
	"  <row after=\"ui\\shell\\adopt\\adopt_bitmap_item\" name=\"bitmapped\" text=\"B\" open=\"xbox/test_screen\"\n"
	"       bitmap=\"xbox/no_such_bitmap\"/>\n"
	"</patch>\n"
	/* too many rows for the screen: not made, its tags left empty */
	"<patch list=\"ui\\shell\\overflow\\overflow_list\" screen=\"ui\\shell\\overflow\\overflow_screen\">\n"
	"  <row after=\"ui\\shell\\overflow\\overflow_item_0\" name=\"overflow_a\" text=\"A\" open=\"xbox/test_screen\"/>\n"
	"</patch>\n"
	/* rows="tall" that would pass the footer once tall: not made, and the map's rows stay as they were */
	"<patch list=\"ui\\shell\\tall_overflow\\tall_overflow_list\" screen=\"ui\\shell\\tall_overflow\\tall_overflow_screen\""
	" rows=\"tall\" row_kind=\"option\" tall_art=\"xbox/test_picture\">\n"
	"  <remove child=\"ui\\shell\\tall_overflow\\tall_overflow_item_0\"/>\n"
	"</patch>\n"
	/* a list the map has not got: not made, nothing used */
	"<patch list=\"ui\\shell\\missing\\missing_list\" screen=\"ui\\shell\\missing\\missing_screen\">\n"
	"  <row after=\"ui\\shell\\missing\\missing_item\" name=\"missing_row\" text=\"MISSING\" open=\"xbox/test_screen\"/>\n"
	"</patch>\n"
	/* a function there is none of: not made, its tags not taken */
	"<patch list=\"ui\\shell\\settings\\other_list\" screen=\"ui\\shell\\settings\\settings_screen\">\n"
	"  <row after=\"ui\\shell\\settings\\other_item_0\" name=\"other_row\" text=\"OTHER\" run=\"no such function\"/>\n"
	"</patch>\n"
	"</menus>\n";

/* the language modes: ID attributes on a widget and a string list, read under each language */
static char const language_xml[] =
	"<menus><widget name=\"lang/widget\" text=\"Hello {name}\\nWorld\" text_id=\"t.hello\"/>"
	"<widget name=\"lang/list_widget\" strings=\"OFF|ON\" strings_ids=\"t.off|t.on\" type=\"spinner\"><on event=\"left_mouse\" run=\"mouse spinner 1wide click\"/></widget>"
	"<strings name=\"lang/list\"><string id=\"t.a\" text=\"Alpha one\"/><string text=\"Plain\"/></strings></menus>\n";
static char const language_bad_xml[] =
	"<menus><widget name=\"lang/bad\" strings=\"A|B\" strings_ids=\"t.a\"/><widget name=\"lang/ok\" text=\"Fine\"/></menus>\n";
static char const *language_name = "";

static char const bad_xml[] =
	"<menus><patch list=\"ui\\shell\\a\" screen=\"ui\\shell\\b\"><row name=\"r\" text=\"R\" open=\"x\"/></patch></menus>\n";

static char const screen_xml[] =
	"<menus><bitmap name=\"xbox/test_picture\"><frame map=\"ui\\shell\\main_menu\\multiplayer_type_select\\mp_options\" index=\"2\" width=\"460\" height=\"230\"/></bitmap>"
	"<bitmap name=\"xbox/test_cached\"><frame map=\"ui\\shell\\main_menu\\multiplayer_type_select\\mp_options\" index=\"0\" cache=\"cache/xbox/v1/extracted.png\" png=\"xbox/art/shipped.png\" width=\"512\" height=\"256\"/>"
	"<frame map=\"ui\\shell\\main_menu\\multiplayer_type_select\\mp_options\" index=\"1\" cache=\"cache/xbox/v1/present.png\" png=\"xbox/art/shipped.png\" width=\"512\" height=\"256\"/>"
	"<frame map=\"ui\\shell\\main_menu\\multiplayer_type_select\\mp_options\" index=\"2\" cache=\"cache/xbox/v1/upgrade.png\" png=\"xbox/art/shipped.png\" width=\"512\" height=\"256\"/></bitmap>"
	"<widget name=\"xbox/test_screen\"><on event=\"x\" run=\"port settings defaults apply\"/>"
	"<on event=\"deleted\" run=\"port settings close\"/></widget>"
	"<widget name=\"xbox/test_spinner\" type=\"spinner\" strings=\"OFF|ON\" setting=\"audio.master\" values=\"0|1\">"
	"<on event=\"created\" run=\"port setting load\"/>"
	"<on event=\"left\" run=\"port setting changed\"/><on event=\"right\" run=\"port setting changed\"/>"
	"<on event=\"stick_left\" run=\"port setting changed\"/><on event=\"stick_right\" run=\"port setting changed\"/></widget>"
	/* (the whole one is declared, and its name says nothing; the one whose name looks like a map's is not whole) */
	"<bitmap name=\"xbox/probe/every_frame\" whole=\"true\"><frame map=\"ui\\shell\\bitmaps\\probe_grafix\" index=\"0\" width=\"256\" height=\"128\"/></bitmap>"
	"<bitmap name=\"xbox/map/ui/shell/bitmaps/probe_grafix\"><frame map=\"ui\\shell\\bitmaps\\probe_grafix\" index=\"0\" width=\"256\" height=\"128\"/></bitmap>"
	"<widget name=\"xbox/test_map_tile\" bitmap=\"xbox/probe/every_frame\" picture_width=\"140\" picture_height=\"114\"/>"
	"<widget name=\"xbox/test_map_one_frame\" bitmap=\"xbox/map/ui/shell/bitmaps/probe_grafix\"/>"
	"<widget name=\"xbox/test_strip\" width=\"300\" height=\"100\" strip=\"fade\"><child widget=\"xbox/test_map_tile\"/></widget>"
	"<widget name=\"xbox/test_row\" width=\"512\" height=\"28\"/>"
	"<bitmap name=\"xbox/browser/b_butn\"><frame png=\"xbox/art/shipped.png\" width=\"32\" height=\"32\"/></bitmap>"
	"<bitmap name=\"xbox/browser/y_butn\"><frame png=\"xbox/art/shipped.png\" width=\"32\" height=\"32\"/></bitmap>"
	"<bitmap name=\"xbox/browser/a_butn\"><frame png=\"xbox/art/shipped.png\" width=\"32\" height=\"32\"/></bitmap>"
	"<bitmap name=\"xbox/browser/x_butn\"><frame png=\"xbox/art/shipped.png\" width=\"32\" height=\"32\"/></bitmap>"
	"<widget name=\"xbox/bar_screen\" width=\"640\" height=\"480\"><bar>"
	"<action slot=\"x\" scope=\"global\" strings=\"HIDE|SHOW\" index=\"1\" run=\"port password togglehide\""
	" while_typing=\"pointer\"/>"
	"<action slot=\"b\" scope=\"back\" text=\"BACK\" focus=\"true\"/>"
	"<action slot=\"y\" scope=\"global\" text=\"CREATE NEW\" run=\"port settings defaults apply\"/>"
	"<action slot=\"a\" scope=\"select\" text=\"SELECT\" focus=\"true\"/></bar></widget>"
	"<widget name=\"xbox/main_menu/multiplayer_type_select/lobby/lobby_screen\"/></menus>\n";

static char const pc_xml[] =
	"<menus><widget name=\"main_menu/main_menu\"/>"
	"<strings name=\"xbox/main_menu/settings_select/player_setup/player_profile_edit/profile_edit_descriptions\">"
	"<string text=\"Rename this profile.\"/></strings>"
	"<strings name=\"xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/playlist_edit_list_extended_dsc_text\">"
	"<string text=\"Rename this gametype.\"/></strings></menus>";

/* (embedded as tools/embed_assets.py has them; the malformed patch is a file of the same name in the menus folder,
which replaces it) */
/* (a picture's "files": the first byte is the texture the stand-in PNG decoder gives, 0 being one that cannot be
drawn) */
static const char shipped_png[] = "S";
/* the declared back scopes: the disc's campaign pause screen returns to the game */
static const char backs_xml[] =
	"<menus>\n\t<back screen=\"ui\\shell\\solo_game\\pause_game\\pause_game\" to=\"game\" />\n</menus>\n";
const struct menu_file_embedded menu_files_embedded[] =
{
	{ "xbox/patches.xml", (const unsigned int *)patches_xml, sizeof(patches_xml) - 1 },
	{ "xbox/test.xml", (const unsigned int *)screen_xml, sizeof(screen_xml) - 1 },
	{ "sources/probe.xml", (const unsigned int *)pc_xml, sizeof(pc_xml) - 1 },
	{ "xbox/art/shipped.png", (const unsigned int *)shipped_png, 1 },
	{ "sources/language.xml", (const unsigned int *)language_xml, sizeof(language_xml) - 1 },
	{ "xbox/backs.xml", (const unsigned int *)backs_xml, sizeof(backs_xml) - 1 },
};
const unsigned int menu_files_embedded_count = 6;

/* ---------- what the game and the platform layer give */

static char mode[32];
static char folder[256];
static long failures;

/* (a development build halts on a patch that overflows its footer; the probe is not one, and checks the list stays the map's) */
int host_development_hooks(void)
{
	return 0;
}

/* fake: prints log lines to the output the test reads */
void platform_log(char const *format, ...)
{
	va_list arguments;

	va_start(arguments, format);
	fputs("log: ", stdout);
	vprintf(format, arguments);
	fputc('\n', stdout);
	va_end(arguments);
}

/* fake: returns the language the probe is run with */
char const *config_string(char const *name)
{
	if (!strcmp(name, "debug.language"))
		return language_name;
	return "";
}

void config_folder(char *path, size_t size)
{
	snprintf(path, size, "%s", folder);
}

int platform_display_resolutions(long *widths, long *heights, int maximum)
{
	(void)widths, (void)heights, (void)maximum;
	return 0;
}

int platform_window_sizes(long *widths, long *heights, int maximum)
{
	(void)widths, (void)heights, (void)maximum;
	return 0;
}

void *global_network_game_server_get(void)
{
	return NULL;
}

unsigned int hud_hires_png_texture(const void *png, unsigned long size, unsigned long *levels)
{
	(void)levels;
	return size ? ((const unsigned char *)png)[0] : 0;
}

unsigned char *hud_hires_png_pixels(const void *png, unsigned long size, unsigned long *width, unsigned long *height)
{
	(void)png; (void)size; (void)width; (void)height;
	return NULL;
}

int posix_make_directory(const char *path)
{
	return mkdir(path, 0755);
}

void gpu_texture_destroy(unsigned int texture)
{
	(void)texture;
}

void display_error(short code, short player, boolean modal, boolean pause)
{
	(void)code; (void)player; (void)modal; (void)pause;
}

void display_error_abort_to_dashboard(short code, boolean optional)
{
	(void)code; (void)optional;
}

boolean pc_menu_profile_edit_begin(boolean keep_picked)
{
	(void)keep_picked;
	return TRUE;
}

boolean pc_menu_profile_prompt_begin(char const *screen_name)
{
	(void)screen_name;
	return TRUE;
}

void pc_menu_profile_prompt_end(void)
{
}

/* pc_menu_screen_open declares a map picker wrapper's entry to menu_functions.c, which this probe does not link */
void ui_widget_port_map_list_declare(int entry)
{
	(void)entry;
}

boolean pc_menu_gametype_setup_active(void)
{
	return FALSE;
}

boolean pc_menu_gametype_edit_begin(void)
{
	return TRUE;
}

int host_sdl_display_max_fps(void)
{
	return 0;
}

static long textures_made;
static boolean reject_texture;

boolean rasterizer_bitmap_new(struct bitmap_data *bitmap)
{
	(void)bitmap;
	if (reject_texture)
		return FALSE;
	textures_made++;
	return TRUE;
}

void rasterizer_bitmap_delete(struct bitmap_data *bitmap)
{
	(void)bitmap;
}

char const *ui_widget_event_handler_function_name(long function_index)
{
	static char const *const names[] = { "NULL", "request del player profile", "mp game player quit" };

	return function_index >= 0 && function_index < (long)NUMBEROF(names) ? names[function_index] : NULL;
}

/* ---------- the map's tag table */

#define MAP_SALT 0x1234
#define TABLE_CAPACITY 256

static struct cache_file_tag_instance map_table[TABLE_CAPACITY];
static long map_count;
static struct cache_file_tag_instance *table;
static long table_count;

/* (the game's measure: here 8 for each character) */
short ui_widget_port_font_text_width(long font_index, void const *text)
{
	unsigned short const *characters = text;
	short width = 0;

	(void)font_index;
	while (characters && *characters++)
		width += 8;
	return width;
}

void *cache_files_tag_instances(long *count)
{
	*count = table_count;
	return table;
}

void cache_files_set_tag_instances(void *instances, long count)
{
	table = instances;
	table_count = count;
}

long tag_loaded(long group_tag, const char *name)
{
	long index;

	for (index = 0; index < table_count; index++)
	{
		if (table[index].group_tag == group_tag && table[index].name && !strcmp(table[index].name, name))
			return table[index].tag_index;
	}
	return NONE;
}

void *tag_get(long group_tag, long tag_index)
{
	(void)group_tag;
	return tag_index == NONE ? NULL : table[DATUM_INDEX_TO_ABSOLUTE_INDEX(tag_index)].base_address;
}

char *tag_get_name(long tag_index)
{
	/* (the game halts for a tag not in its table: a reference to a tag a patch has not written yet has no name) */
	if (table[DATUM_INDEX_TO_ABSOLUTE_INDEX(tag_index)].tag_index != tag_index)
	{
		printf("FAIL: the name of %lx, which is not in the table yet\n", (unsigned long)tag_index);
		failures++;
		return "";
	}
	return table[DATUM_INDEX_TO_ABSOLUTE_INDEX(tag_index)].name;
}

static long map_add(long group_tag, char const *name, void *base)
{
	long index = map_count++;

	map_table[index].group_tag = group_tag;
	map_table[index].parent_group_tags[0] = map_table[index].parent_group_tags[1] = NONE;
	map_table[index].tag_index = (MAP_SALT << 16) | index;
	map_table[index].name = (char *)name;
	map_table[index].base_address = base;
	table = map_table;
	table_count = map_count;
	return map_table[index].tag_index;
}

static struct ui_widget_definition *widget(short type, short left, short top, short right, short bottom)
{
	struct ui_widget_definition *definition = calloc(1, sizeof(*definition));

	definition->type = type;
	definition->bounds.x0 = left;
	definition->bounds.y0 = top;
	definition->bounds.x1 = right;
	definition->bounds.y1 = bottom;
	reference_clear(&definition->text_label_string_list, UNICODE_STRING_LIST_TAG);
	reference_clear(&definition->background_bitmap, BITMAP_GROUP_TAG);
	reference_clear(&definition->extended_description_widget, UI_WIDGET_DEFINITION_TAG);
	return definition;
}

static long widget_add(char const *name, short type, short left, short top, short right, short bottom)
{
	return map_add(UI_WIDGET_DEFINITION_TAG, name, widget(type, left, top, right, bottom));
}

static struct ui_widget_definition *definition_of(long tag)
{
	return tag_get(UI_WIDGET_DEFINITION_TAG, tag);
}

/* the widget's children: tags and offsets */
static void children_set(long parent, long count, long const *tags, short const *xs, short const *ys)
{
	struct ui_widget_child_reference *children = calloc(count, sizeof(*children));
	long child;

	for (child = 0; child < count; child++)
	{
		char const *leaf = strrchr(tag_get_name(tags[child]), '\\') + 1;

		reference_set(&children[child].widget_tag, UI_WIDGET_DEFINITION_TAG, tags[child]);
		strncpy(children[child].name, leaf, sizeof(children[child].name) - 1);
		children[child].horizontal_offset = xs[child];
		children[child].vertical_offset = ys[child];
	}
	definition_of(parent)->child_widgets.count = count;
	definition_of(parent)->child_widgets.address = children;
}

/* a row: A and Start opening a screen and running a function, and a game
data input */
static long row_add(char const *name, short left, short top, short right, short bottom, short function)
{
	long tag = widget_add(name, _widget_type_text_box, left, top, right, bottom);
	struct ui_widget_definition *definition = definition_of(tag);
	struct ui_widget_event_handler_reference *handlers = calloc(3, sizeof(*handlers));
	struct ui_widget_game_data_input_reference *inputs = calloc(1, sizeof(*inputs));
	long handler;

	for (handler = 0; handler < 3; handler++)
	{
		handlers[handler].event_type = (short)(handler == 0 ? 24 : handler == 1 ? 0 : 12);
		handlers[handler].flags = FLAG(_event_handler_run_function_bit);
		handlers[handler].function = function;
		reference_clear(&handlers[handler].widget_tag, UI_WIDGET_DEFINITION_TAG);
		reference_clear(&handlers[handler].sound_effect, SOUND_TAG);
	}
	definition->event_handlers.count = 3;
	definition->event_handlers.address = handlers;
	inputs[0].function = 40;
	definition->game_data_inputs.count = 1;
	definition->game_data_inputs.address = inputs;
	return tag;
}

static long strings_add(char const *name, long count)
{
	struct string_list *list = calloc(1, sizeof(*list));
	struct string_list_entry *entries = calloc(count, sizeof(*entries));
	long index;

	for (index = 0; index < count; index++)
	{
		unsigned short *text = calloc(16, sizeof(*text));
		char ascii[16];

		snprintf(ascii, sizeof(ascii), "map %ld", index);
		entries[index].string.size = halo_menus_utf16(ascii, text, 16) * 2;
		entries[index].string.address = text;
	}
	list->strings.count = count;
	list->strings.address = entries;
	return map_add(UNICODE_STRING_LIST_TAG, name, list);
}

/* a picture of count frames, one sequence of them all, each its own size */
static long bitmap_add(char const *name, long count)
{
	struct bitmap_group *group = calloc(1, sizeof(*group));
	struct bitmap_group_sequence *sequence = calloc(1, sizeof(*sequence));
	struct bitmap_data *bitmaps = calloc(count, sizeof(*bitmaps));
	long index;

	for (index = 0; index < count; index++)
	{
		bitmaps[index].width = (short)(300 + index);
		bitmaps[index].height = 240;
		bitmaps[index].pixels_offset = 1000 * (index + 1);
		bitmaps[index].cache_block_index = 7;
	}
	sequence->bitmap_count = (short)count;
	group->sequences.count = 1;
	group->sequences.address = sequence;
	group->bitmaps.count = count;
	group->bitmaps.address = bitmaps;
	return map_add(BITMAP_GROUP_TAG, name, group);
}

/* a description panel: a picture and a text, in that order or the other */
static long panel_add(char const *name, char const *picture_name, char const *text_name, char const *strings_name,
	char const *bitmap_name, long string_count, long frame_count, boolean text_first)
{
	long panel = widget_add(name, _widget_type_container, 275, 78, 595, 400);
	long picture = widget_add(picture_name, _widget_type_container, 288, 82, 595, 326);
	long text = widget_add(text_name, _widget_type_text_box, 290, 285, 580, 390);
	long parts[2];
	short const zero[2] = { 0, 0 };

	reference_set(&definition_of(picture)->background_bitmap, BITMAP_GROUP_TAG, bitmap_add(bitmap_name, frame_count));
	reference_set(&definition_of(text)->text_label_string_list, UNICODE_STRING_LIST_TAG,
		strings_add(strings_name, string_count));
	parts[0] = text_first ? text : picture;
	parts[1] = text_first ? picture : text;
	children_set(panel, 2, parts, zero, zero);
	return panel;
}

#define MP "ui\\shell\\main_menu\\multiplayer_type_select\\"
#define PE "ui\\shell\\main_menu\\settings_select\\player_setup\\player_profile_edit\\"
#define MM "ui\\shell\\main_menu\\"

static long mp_screen, mp_list, mp_blueline, mp_key, pe_screen, pe_list, pe_blueline, mm_screen, mm_list;
static long st_screen, st_list, ov_list, other_list, to_list, to_rows[5];

static void adopt_build(void);
static void options_build(void);
static void pictures_build(void);

static void map_build(void)
{
	adopt_build();
	options_build();
	pictures_build();
	/* The spinner resolves its default font, but this probe does not render it. */
	map_add(FONT_TAG, "ui\\large_ui", calloc(1, 1));
	/* a map picture of several frames, which a tile wrapper names */
	bitmap_add("ui\\shell\\bitmaps\\probe_grafix", 3);
	/* the multiplayer type screen (bounds and offsets as the Xbox's ui.map has them) */
	{
		long rows[4], children[4];
		short const xs[4] = { 0, 0, 0, 0 }, ys[4] = { -33, -33, -33, -11 };
		short const screen_xs[4] = { 0, 0, 0, 64 }, screen_ys[4] = { 0, 0, 0, 186 };

		widget_add(MP "connected\\4way_start2join_screen", _widget_type_container, 0, 0, 640, 480);
		rows[0] = row_add(MP "multiplayer_type_coop_item", 51, 111, 283, 143, 22);
		rows[1] = row_add(MP "multiplayer_type_split_item", 51, 144, 283, 176, 0);
		rows[2] = row_add(MP "multiplayer_type_conn_item", 51, 177, 283, 209, 91);
		rows[3] = row_add(MP "multiplayer_type_gametypes_item", 51, 210, 283, 242, 0);
		mp_list = widget_add(MP "multiplayer_type_select_list", _widget_type_column_list, 0, 0, 640, 480);
		children_set(mp_list, 4, rows, xs, ys);
		reference_set(&definition_of(mp_list)->extended_description_widget, UI_WIDGET_DEFINITION_TAG,
			panel_add(MP "multiplayer_type_list_ext_desc", MP "multiplayer_options_pic", MP "multiplayer_options_txt",
				MP "multiplayer_option_descriptions", MP "mp_options", 4, 4, FALSE));
		children[0] = widget_add(MP "header_multiplayer", _widget_type_container, 35, 11, 298, 70);
		children[1] = mp_list;
		children[2] = mp_key = widget_add(MM "button_key", _widget_type_container, 371, 414, 577, 440);
		children[3] = mp_blueline = widget_add(MM "blueline", _widget_type_container, 0, 0, 192, 2);
		mp_screen = widget_add(MP "multiplayer_type_select_screen", _widget_type_container, 0, 0, 640, 480);
		children_set(mp_screen, 4, children, screen_xs, screen_ys);
	}
	/* the disc's campaign pause screen, which a campaign map has (the menus declare it returns to the game) */
	widget_add("ui\\shell\\solo_game\\pause_game\\pause_game", _widget_type_container, 0, 0, 640, 480);
	/* the profile edit screen */
	{
		long rows[5], children[8];
		short const xs[5] = { 0, 0, 0, 0, 0 }, ys[5] = { 0, 0, 0, 0, 22 };
		short const screen_xs[8] = { 0, 368, 0, 432, 346, 471, 492, 64 };
		short const screen_ys[8] = { 0, 414, 0, 353, 414, 414, 414, 220 };

		rows[0] = row_add(PE "name_profile_item", 51, 78, 283, 110, 66);
		rows[1] = row_add(PE "controller_setup_profile_item", 51, 111, 283, 143, 0);
		rows[2] = row_add(PE "advanced_controls_profile_item", 51, 144, 283, 176, 0);
		rows[3] = row_add(PE "color_profile_item", 51, 177, 283, 210, 0);
		rows[4] = row_add(PE "save_changes_profile_item", 51, 211, 283, 244, 67);
		pe_list = widget_add(PE "profile_edit_select_list", _widget_type_column_list, 0, 0, 640, 480);
		children_set(pe_list, 5, rows, xs, ys);
		/* (more strings than frames: the added ones are numbered past both) */
		reference_set(&definition_of(pe_list)->extended_description_widget, UI_WIDGET_DEFINITION_TAG,
			panel_add(PE "profile_edit_extended_description", PE "profile_edit_extended_desc_pic",
				PE "profile_edit_extended_desc_text", PE "profile_edit_descriptions", PE "profile_options", 6, 5, TRUE));
		children[0] = widget_add(PE "header_profile_settings", _widget_type_container, 35, 11, 490, 70);
		children[1] = widget_add(MM "=cancel", _widget_type_text_box, 0, 0, 100, 22);
		children[2] = pe_list;
		children[3] = widget_add(PE "profile_label", _widget_type_text_box, 0, 0, 400, 22);
		children[4] = widget_add(MM "b_butn", _widget_type_container, 0, 0, 21, 26);
		children[5] = widget_add(MM "a_butn", _widget_type_container, 0, 0, 21, 26);
		children[6] = widget_add(MM "=accept", _widget_type_text_box, 0, 0, 95, 22);
		children[7] = pe_blueline = mp_blueline;
		pe_screen = widget_add(PE "player_profile_edit_screen", _widget_type_container, 0, 0, 640, 480);
		/* the hub and a settings page of the Xbox look, for the BACK walk below */
		widget_add("pc\\xbox\\settings\\settings_screen", _widget_type_container, 0, 0, 640, 480);
		widget_add("pc\\xbox\\settings\\video_settings\\video_settings_screen", _widget_type_container, 0, 0, 640, 480);
		children_set(pe_screen, 8, children, screen_xs, screen_ys);
	}
	/* the main menu */
	{
		long rows[4], children[3];
		short const xs[4] = { 194, 192, 192, 192 }, ys[4] = { 247, 283, 319, 355 };
		short const screen_xs[3] = { 0, 0, 450 }, screen_ys[3] = { 28, 0, 400 };

		rows[0] = row_add(MM "main_menu_item_load_camp", 0, 0, 256, 33, 101);
		rows[1] = row_add(MM "main_menu_item_multiplayer", 0, 0, 256, 33, 0);
		rows[2] = row_add(MM "main_menu_item_settings", 0, 0, 256, 33, 0);
		rows[3] = row_add(MM "main_menu_item_game_demos", 0, 0, 256, 33, 87);
		mm_list = widget_add(MM "main_menu_select_list", _widget_type_column_list, 0, 0, 640, 480);
		children_set(mm_list, 4, rows, xs, ys);
		children[0] = widget_add(MM "halo_logo", _widget_type_container, 0, 0, 640, 256);
		children[1] = mm_list;
		children[2] = widget_add(MM "build_number", _widget_type_text_box, 0, 0, 150, 20);
		mm_screen = widget_add(MM "main_menu", _widget_type_container, 0, 0, 640, 480);
		children_set(mm_screen, 3, children, screen_xs, screen_ys);
	}
	/* a settings screen of four rows 30 apart and a line below them; a second list on it */
	{
		long rows[4], others[1], children[3];
		short const xs[4] = { 0, 0, 0, 0 }, ys[4] = { 73, 103, 133, 163 };
		short const screen_xs[3] = { 0, 40, 0 }, screen_ys[3] = { 0, 200, 0 };

		rows[0] = row_add("ui\\shell\\settings\\settings_item_0", 54, 0, 300, 28, 0);
		rows[1] = row_add("ui\\shell\\settings\\settings_item_1", 54, 0, 300, 28, 0);
		rows[2] = row_add("ui\\shell\\settings\\settings_item_2", 54, 0, 300, 28, 0);
		rows[3] = row_add("ui\\shell\\settings\\settings_item_3", 54, 0, 300, 28, 0);
		st_list = widget_add("ui\\shell\\settings\\settings_list", _widget_type_column_list, 0, 0, 640, 480);
		children_set(st_list, 4, rows, xs, ys);
		others[0] = row_add("ui\\shell\\settings\\other_item_0", 54, 300, 300, 328, 0);
		other_list = widget_add("ui\\shell\\settings\\other_list", _widget_type_column_list, 0, 0, 640, 480);
		children_set(other_list, 1, others, xs, ys);
		children[0] = st_list;
		children[1] = widget_add("ui\\shell\\settings\\settings_line", _widget_type_container, 0, 0, 192, 2);
		children[2] = other_list;
		st_screen = widget_add("ui\\shell\\settings\\settings_screen", _widget_type_container, 0, 0, 640, 480);
		children_set(st_screen, 3, children, screen_xs, screen_ys);
	}
	/* a list at the bottom of its screen, with no room for more rows */
	{
		long rows[2], children[2];
		short const xs[2] = { 0, 0 }, ys[2] = { 330, 370 };
		short const screen_xs[2] = { 0, 300 }, screen_ys[2] = { 0, 414 };

		rows[0] = row_add("ui\\shell\\overflow\\overflow_item_0", 51, 0, 283, 33, 0);
		rows[1] = row_add("ui\\shell\\overflow\\overflow_item_1", 51, 0, 283, 33, 0);
		ov_list = widget_add("ui\\shell\\overflow\\overflow_list", _widget_type_column_list, 0, 0, 640, 480);
		children_set(ov_list, 2, rows, xs, ys);
		children[0] = ov_list;
		long legend = widget_add("ui\\shell\\overflow\\a_butn", _widget_type_container, 0, 7, 21, 33);
		short const legend_x[1] = { 0 }, legend_y[1] = { 7 };

		children[1] = widget_add("ui\\shell\\overflow\\button_key_options", _widget_type_container, 0, 0, 300, 26);
		children_set(children[1], 1, &legend, legend_x, legend_y);
		children_set(widget_add("ui\\shell\\overflow\\overflow_screen", _widget_type_container, 0, 0, 640, 480),
			2, children, screen_xs, screen_ys);
	}
	/* a list whose rows fit at 27 units apart (the last ends at the footer) but not on the standard tall pitch */
	{
		long children[2];
		short const xs[5] = { 0, 0, 0, 0, 0 }, ys[5] = { 300, 327, 354, 381, 408 };
		short const screen_xs[2] = { 0, 300 }, screen_ys[2] = { 0, 414 };
		char name[64];
		long row;

		for (row = 0; row < 5; row++)
		{
			snprintf(name, sizeof(name), "ui\\shell\\tall_overflow\\tall_overflow_item_%ld", row);
			to_rows[row] = row_add(strdup(name), 51, 0, 283, 26, 0);
		}
		to_list = widget_add("ui\\shell\\tall_overflow\\tall_overflow_list", _widget_type_column_list, 0, 0, 640, 480);
		children_set(to_list, 5, to_rows, xs, ys);
		children[0] = to_list;
		long legend = widget_add("ui\\shell\\tall_overflow\\a_butn", _widget_type_container, 0, 7, 21, 33);
		short const legend_x[1] = { 0 }, legend_y[1] = { 7 };

		children[1] = widget_add("ui\\shell\\tall_overflow\\button_key_options", _widget_type_container, 0, 0, 300, 26);
		children_set(children[1], 1, &legend, legend_x, legend_y);
		children_set(widget_add("ui\\shell\\tall_overflow\\tall_overflow_screen", _widget_type_container, 0, 0, 640, 480),
			2, children, screen_xs, screen_ys);
	}
}

static long ad_screen, ad_list, ad_other_list, ad_map_list, ad_bitmap_list, ad_text;

/* three lists on one screen, for the rows that are our widgets as they are */
static void adopt_build(void)
{
	long rows[2], others[1], maps[1], bitmaps[1], children[4];
	short const xs[2] = { 0, 0 }, ys[2] = { 73, 103 }, zero[1] = { 0 }, screen_xs[4] = { 0, 0, 0, 0 };
	short const screen_ys[4] = { 0, 0, 0, 0 };

	rows[0] = row_add("ui\\shell\\adopt\\adopt_item_0", 54, 0, 300, 28, 0);
	rows[1] = row_add("ui\\shell\\adopt\\adopt_item_1", 54, 0, 300, 28, 0);
	ad_list = widget_add("ui\\shell\\adopt\\adopt_list", _widget_type_column_list, 0, 0, 640, 480);
	children_set(ad_list, 2, rows, xs, ys);
	/* (a description of one text, whose strings are the rows' values' in turn) */
	ad_text = widget_add("ui\\shell\\adopt\\adopt_help", _widget_type_text_box, 68, 321, 550, 400);
	reference_set(&definition_of(ad_text)->text_label_string_list, UNICODE_STRING_LIST_TAG,
		strings_add("ui\\shell\\adopt\\adopt_help_strings", 4));
	reference_set(&definition_of(ad_list)->extended_description_widget, UI_WIDGET_DEFINITION_TAG, ad_text);
	others[0] = row_add("ui\\shell\\adopt\\adopt_other_item", 54, 0, 300, 28, 0);
	ad_other_list = widget_add("ui\\shell\\adopt\\adopt_other_list", _widget_type_column_list, 0, 0, 640, 480);
	children_set(ad_other_list, 1, others, zero, zero);
	maps[0] = row_add("ui\\shell\\adopt\\adopt_map_item", 54, 0, 300, 28, 0);
	ad_map_list = widget_add("ui\\shell\\adopt\\adopt_map_list", _widget_type_column_list, 0, 0, 640, 480);
	children_set(ad_map_list, 1, maps, zero, zero);
	bitmaps[0] = row_add("ui\\shell\\adopt\\adopt_bitmap_item", 54, 0, 300, 28, 0);
	ad_bitmap_list = widget_add("ui\\shell\\adopt\\adopt_bitmap_list", _widget_type_column_list, 0, 0, 640, 480);
	children_set(ad_bitmap_list, 1, bitmaps, zero, zero);
	children[0] = ad_list;
	children[1] = ad_other_list;
	children[2] = ad_map_list;
	children[3] = ad_bitmap_list;
	ad_screen = widget_add("ui\\shell\\adopt\\adopt_screen", _widget_type_container, 0, 0, 640, 480);
	children_set(ad_screen, 4, children, screen_xs, screen_ys);
}

static long op_list, op_rows[3];

/* an option list as the gametype editor's are: three rows, each with a spinner of 2, 3 and 2 values, and a
description of one text whose seven strings are the rows' values' helps in turn */
static void options_build(void)
{
	static char const *const names[3] = { "first", "second", "third" };
	long const values[3] = { 2, 3, 2 };
	long rows[3], children[1], text, row;
	short const xs[3] = { 54, 54, 54 }, ys[3] = { 73, 103, 133 }, zero[1] = { 0 };

	for (row = 0; row < 3; row++)
	{
		char name[96];
		long spinner;

		snprintf(name, sizeof(name), "ui\\shell\\options\\%s_spinner", names[row]);
		/* (as the map's are: each as wide as its author made it, here 100, 60 and 100) */
		spinner = widget_add(name, _widget_type_spinner_list, 300, 0, row == 1 ? 360 : 400, 28);
		definition_of(spinner)->text_font.index = 0;
		snprintf(name, sizeof(name), "ui\\shell\\options\\%s_values", names[row]);
		reference_set(&definition_of(spinner)->text_label_string_list, UNICODE_STRING_LIST_TAG,
			strings_add(strdup(name), values[row]));
		snprintf(name, sizeof(name), "ui\\shell\\options\\op_%s", names[row]);
		rows[row] = row_add(strdup(name), 54, 0, 566, 28, 0);
		children_set(rows[row], 1, &spinner, zero, zero);
	}
	op_list = widget_add("ui\\shell\\options\\options_list", _widget_type_column_list, 0, 0, 640, 480);
	children_set(op_list, 3, rows, xs, ys);
	memcpy(op_rows, rows, sizeof(op_rows));
	text = widget_add("ui\\shell\\options\\options_help", _widget_type_text_box, 68, 321, 550, 400);
	reference_set(&definition_of(text)->text_label_string_list, UNICODE_STRING_LIST_TAG,
		strings_add("ui\\shell\\options\\options_help_strings", 7));
	reference_set(&definition_of(op_list)->extended_description_widget, UI_WIDGET_DEFINITION_TAG, text);
	children[0] = op_list;
	children_set(widget_add("ui\\shell\\options\\options_screen", _widget_type_container, 0, 0, 640, 480),
		1, children, zero, zero);
}

static long pic_list, pic_rows[4], pic_line, pic_screen;

/* a picture list as the multiplayer type list is: four text rows 32 units tall on a 33 pitch, placed by their own
bounds (the list's offsets 0), the last 22 units further down, the first drawing the top art */
static void pictures_build(void)
{
	long children[2], row;
	short const xs[4] = { 0, 0, 0, 0 }, ys[4] = { 0, 0, 0, 22 }, zero[2] = { 0, 0 };

	for (row = 0; row < 4; row++)
	{
		char name[96];

		snprintf(name, sizeof(name), "ui\\shell\\pictures\\picture_item_%ld", row);
		pic_rows[row] = row_add(strdup(name), 51, (short)(78 + row * 33), 283, (short)(110 + row * 33), 0);
		definition_of(pic_rows[row])->vertical_offset = 3;
	}
	pic_list = widget_add("ui\\shell\\pictures\\picture_list", _widget_type_column_list, 0, 0, 640, 480);
	children_set(pic_list, 4, pic_rows, xs, ys);
	children[0] = pic_list;
	/* (and a line in the gap before the last row, as the multiplayer type screen has) */
	children[1] = pic_line = widget_add("ui\\shell\\pictures\\picture_line", _widget_type_container, 64, 190, 256, 192);
	pic_screen = widget_add("ui\\shell\\pictures\\picture_screen", _widget_type_container, 0, 0, 640, 480);
	children_set(pic_screen, 2, children, zero, zero);
}

/* ---------- the checks */

static void check(boolean ok, char const *format, ...)
{
	va_list arguments;

	va_start(arguments, format);
	fputs(ok ? "ok: " : "FAIL: ", stdout);
	vprintf(format, arguments);
	fputc('\n', stdout);
	va_end(arguments);
	if (!ok)
		failures++;
}

static struct ui_widget_child_reference *children_of(long tag)
{
	return definition_of(tag)->child_widgets.address;
}

static long child_count(long tag)
{
	return definition_of(tag)->child_widgets.count;
}

/* the rows' tops on the screen (the list at offset 0) */
static void check_rows(char const *what, long list, short const *tops, long count)
{
	long row;

	check(child_count(list) == count, "%s has %ld rows (%ld)", what, count, child_count(list));
	for (row = 0; row < count && row < child_count(list); row++)
	{
		struct ui_widget_child_reference const *reference = &children_of(list)[row];
		short top = (short)(definition_of(reference->widget_tag.index)->bounds.y0 + reference->vertical_offset);

		check(top == tops[row], "%s row %ld (%s) at %d (%d)", what, row, reference->name, tops[row], top);
	}
}

static short child_top(long screen, long child)
{
	struct ui_widget_child_reference const *reference = &children_of(screen)[child];

	return (short)(definition_of(reference->widget_tag.index)->bounds.y0 + reference->vertical_offset);
}

static short description_of(long list, long row)
{
	short description;

	pc_menu_patch_list_index(list, children_of(list)[row].widget_tag.index, &description);
	return description;
}

static void check_descriptions(char const *what, long list, short const *expected)
{
	long row;
	short description;

	check(pc_menu_patch_list_index(list, NONE, &description), "%s is a patched list", what);
	for (row = 0; row < child_count(list); row++)
	{
		check(description_of(list, row) == expected[row], "%s row %ld (%s) shows description %d (%d)", what, row,
			children_of(list)[row].name, expected[row], description_of(list, row));
	}
}

static boolean string_is(struct string_list const *list, long index, char const *text)
{
	unsigned short expected[256];
	long length = halo_menus_utf16(text, expected, 256);
	struct string_list_entry const *entry = (struct string_list_entry const *)list->strings.address + index;

	return index < list->strings.count && entry->string.size == length * 2 &&
		!memcmp(entry->string.address, expected, length * 2);
}

static struct ui_widget_definition const *row_definition(long list, long row)
{
	return definition_of(children_of(list)[row].widget_tag.index);
}

static void check_row_copy(long list, long row, char const *name, char const *text, long run, long open)
{
	struct ui_widget_definition const *definition = row_definition(list, row);
	struct ui_widget_event_handler_reference const *handlers = definition->event_handlers.address;
	struct string_list const *strings = tag_get(UNICODE_STRING_LIST_TAG, definition->text_label_string_list.index);
	long handler;
	boolean handlers_ok = definition->event_handlers.count >= 2;

	check(!strcmp(definition->name, name), "row %s is named so (%s)", name, definition->name);
	check(!strcmp(children_of(list)[row].name, name), "row %s's reference is named so", name);
	check(pc_menu_tag(children_of(list)[row].widget_tag.index), "row %s is one of our tags", name);
	check(strings && string_is(strings, 0, text) && definition->string_list_index == 0, "row %s reads %s", name, text);
	check(definition->game_data_inputs.count == 0, "row %s has no game data inputs", name);
	for (handler = 0; handlers_ok && handler < 2; handler++)
	{
		handlers_ok = handlers[handler].event_type == (handler ? 12 : 0) &&
			(run == NONE ? !TEST_FLAG(handlers[handler].flags, _event_handler_run_function_bit) :
				TEST_FLAG(handlers[handler].flags, _event_handler_run_function_bit) && handlers[handler].function == run) &&
			(open == NONE ? !TEST_FLAG(handlers[handler].flags, _event_handler_open_widget_bit) :
				TEST_FLAG(handlers[handler].flags, _event_handler_open_widget_bit) &&
					handlers[handler].widget_tag.index == open);
	}
	check(handlers_ok, "row %s has A and Start, running %ld and opening %lx", name, run, (unsigned long)open);
}

/* a declared bar (<bar>): the reader makes each action's glyph and caption in its slot on the legend line, the engine
is told each one's slot and scope, and a run= action is the screen's handler for its button */
static void check_bar(void)
{
	static struct
	{
		char const *glyph, *caption;
		unsigned char slot, scope;
		short x;
	} const actions[] =
	{
		{ "pc\\xbox\\bar_screen\\bar\\x_butn", "pc\\xbox\\bar_screen\\bar\\x_caption", HALO_MENU_SLOT_X, HALO_MENU_SCOPE_GLOBAL,
			MENU_BAR_SLOT_X_X0 + MENU_BAR_INSET },
		{ "pc\\xbox\\bar_screen\\bar\\b_butn", "pc\\xbox\\bar_screen\\bar\\b_caption", HALO_MENU_SLOT_B, HALO_MENU_SCOPE_BACK,
			MENU_BAR_SLOT_B_X0 + MENU_BAR_INSET },
		{ "pc\\xbox\\bar_screen\\bar\\y_butn", "pc\\xbox\\bar_screen\\bar\\y_caption", HALO_MENU_SLOT_Y, HALO_MENU_SCOPE_GLOBAL,
			MENU_BAR_SLOT_Y_X0 + MENU_BAR_INSET },
		{ "pc\\xbox\\bar_screen\\bar\\a_butn", "pc\\xbox\\bar_screen\\bar\\a_caption", HALO_MENU_SLOT_A, HALO_MENU_SCOPE_SELECT,
			MENU_BAR_SLOT_A_X0 + MENU_BAR_INSET },
	};
	long screen = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\bar_screen");
	long defaults = PC_MENU_FUNCTION_BASE + name_index("port settings defaults apply", port_function_names,
		NUMBEROF(port_function_names));
	long togglehide = PC_MENU_FUNCTION_BASE + name_index("port password togglehide", port_function_names,
		NUMBEROF(port_function_names));
	struct ui_widget_definition const *definition;
	struct ui_widget_event_handler_reference const *handlers;
	long action, handler, y_handlers = 0, x_handlers = 0, other_handlers = 0;
	long x_caption = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\bar_screen\\bar\\x_caption");

	check(screen != NONE, "the bar's screen is in the table");
	if (screen == NONE)
		return;
	check(child_count(screen) == 8, "four actions, a glyph and a caption each (%ld children)", child_count(screen));
	/* strings= is a caption the port picks at run time (ui_widget_port_bar_caption): a list, index= shown first */
	if (x_caption != NONE)
	{
		struct ui_widget_definition const *caption = definition_of(x_caption);
		struct string_list const *strings = tag_get(UNICODE_STRING_LIST_TAG, caption->text_label_string_list.index);

		check(strings && strings->strings.count == 2 && string_is(strings, 0, "HIDE") && string_is(strings, 1, "SHOW"),
			"an action's strings are its caption's list");
		check(caption->string_list_index == 1, "index= is the caption shown first (%d)", caption->string_list_index);
	}
	for (action = 0; action < 4; action++)
	{
		long parts[2];
		int part;

		parts[0] = tag_loaded(UI_WIDGET_DEFINITION_TAG, actions[action].glyph);
		parts[1] = tag_loaded(UI_WIDGET_DEFINITION_TAG, actions[action].caption);
		for (part = 0; part < 2; part++)
		{
			struct halo_menu_meta const *meta = pc_menu_meta(parts[part]);
			long child, found = NONE;

			check(parts[part] != NONE, "%s is made", part ? actions[action].caption : actions[action].glyph);
			if (parts[part] == NONE)
				continue;
			check(meta->role == HALO_MENU_ROLE_BAR_ACTION && meta->slot == actions[action].slot &&
				meta->scope == actions[action].scope, "%s: slot and scope are noted (%d %d %d)",
				part ? actions[action].caption : actions[action].glyph, meta->role, meta->slot, meta->scope);
			/* while_typing="pointer" is noted on X's parts only: its key is a letter while typing */
			check(meta->typing == (actions[action].slot == HALO_MENU_SLOT_X ? HALO_MENU_TYPING_POINTER :
				HALO_MENU_TYPING_KEY), "%s: what its key does while typing is noted (%d)",
				part ? actions[action].caption : actions[action].glyph, meta->typing);
			for (child = 0; child < child_count(screen); child++)
				if (children_of(screen)[child].widget_tag.index == parts[part]) found = child;
			check(found != NONE, "a bar action is the screen's child");
			if (found != NONE)
				check(children_of(screen)[found].horizontal_offset == actions[action].x + part * MENU_BAR_CAPTION_OFFSET &&
					children_of(screen)[found].vertical_offset == MENU_LEGEND_Y,
					"a bar action sits in its slot on the legend line (%d, %d)",
					children_of(screen)[found].horizontal_offset, children_of(screen)[found].vertical_offset);
		}
	}
	check(tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\bar_screen\\bar\\y_caption_2") == NONE,
		"a bar has only the actions it declares");
	definition = definition_of(screen);
	handlers = definition->event_handlers.address;
	for (handler = 0; handler < definition->event_handlers.count; handler++)
	{
		if (handlers[handler].event_type == 3 && TEST_FLAG(handlers[handler].flags, _event_handler_run_function_bit) &&
			handlers[handler].function == defaults)
			y_handlers++;
		else if (handlers[handler].event_type == 2 &&
			TEST_FLAG(handlers[handler].flags, _event_handler_run_function_bit) && handlers[handler].function == togglehide)
			x_handlers++;
		else
			other_handlers++;
	}
	check(y_handlers == 1 && x_handlers == 1 && other_handlers == 0,
		"the Y and X actions run on their buttons; focus actions add no handler (%ld, %ld, %ld)",
		y_handlers, x_handlers, other_handlers);
}

static void check_apple(boolean tvos)
{
	long test_screen = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\test_screen");
	long set_mode = PC_MENU_FUNCTION_BASE + name_index("mp type set mode", port_function_names,
		NUMBEROF(port_function_names));
	long counted, used, index, empty = 0;

	check(test_screen != NONE, "our screen is in the table");
	check_bar();
	/* the multiplayer type list: SYSTEM LINK (replaced), INTERNET, DIRECT LINK, then EDIT GAMETYPES 66 lower */
	{
		short const tops[6] = { 78, 111, 144, 177, 210, 265 };
		short const descriptions[6] = { 0, 1, 2, 4, 6, 3 };
		struct ui_widget_definition const *text = definition_of(children_of(
			definition_of(mp_list)->extended_description_widget.index)[1].widget_tag.index);
		struct ui_widget_definition const *picture = definition_of(children_of(
			definition_of(mp_list)->extended_description_widget.index)[0].widget_tag.index);
		struct string_list const *strings = tag_get(UNICODE_STRING_LIST_TAG, text->text_label_string_list.index);
		struct bitmap_group const *group = bitmap_group_get(picture->background_bitmap.index);
		struct bitmap_group_sequence const *sequence = group->sequences.address;
		struct bitmap_data const *frames = group->bitmaps.address;

		check_rows("multiplayer type", mp_list, tops, 6);
		check_row_copy(mp_list, 2, "multiplayer_type_join_lan", "SYSTEM LINK PLAY", set_mode,
			tag_loaded(UI_WIDGET_DEFINITION_TAG, MP "connected\\4way_start2join_screen"));
		check_row_copy(mp_list, 3, "multiplayer_type_internet", "INTERNET", set_mode, test_screen);
		check_row_copy(mp_list, 4, "multiplayer_type_join_direct", "DIRECT LINK", set_mode, test_screen);
		check(row_definition(mp_list, 3)->event_handlers.count == 2, "a row has only A and Start");
		check(TEST_FLAG(((struct ui_widget_event_handler_reference const *)row_definition(mp_list, 3)->
			event_handlers.address)->flags, _event_handler_try_to_branch_on_failure_bit),
			"a row that runs and opens opens only when its function succeeds");
		check(!strcmp(children_of(mp_list)[5].name, "multiplayer_type_gametypes_item"), "EDIT GAMETYPES is the map's");
		check_descriptions("multiplayer type", mp_list, descriptions);
		check(child_top(mp_screen, 3) == 252, "the line below the rows moved to 252 (%d)", child_top(mp_screen, 3));
		check(child_top(mp_screen, 2) == 414, "the legend stayed at 414 (%d)", child_top(mp_screen, 2));
		check(child_top(mp_screen, 0) == 11, "the header stayed (%d)", child_top(mp_screen, 0));
		check(strings->strings.count == 8, "the descriptions are added after the map's four (%ld)", (long)strings->strings.count);
		check(string_is(strings, 3, "map 3"), "string 3 is the map's");
		check(string_is(strings, 4, "Browse and host games on the Internet."), "string 4 is the internet description");
		check(string_is(strings, 6, "Join a game by its code."), "string 6 is the direct description");
		check(string_is(strings, 7, "Split screen on iPhone needs\\ncontrollers for extra players."), "string 7 is the split need-controller text");
		check(group->bitmaps.count == 8 && sequence->bitmap_count == 8 && sequence->first_bitmap_index == 0,
			"the picture has eight frames in its sequence (%ld, %d)", group->bitmaps.count, sequence->bitmap_count);
		check(frames[4].pixels_offset == frames[3].pixels_offset && frames[4].width == frames[3].width &&
			frames[4].cache_block_index == NONE, "INTERNET's picture is a copy of frame 3");
		check(frames[6].width == frames[0].width && frames[6].height == frames[0].height &&
			frames[6].tag_index == picture->background_bitmap.index && frames[6].signature == BITMAP_GROUP_TAG,
			"DIRECT LINK's picture is a PNG of ours at the first frame's size");
		check(frames[7].pixels_offset == frames[1].pixels_offset && frames[7].width == frames[1].width,
			"the need-controller picture is a copy of frame 1");
		/* each row's condition is a flag on its own reference and nowhere else, and a disabled row's alternate is
		the description of the row the patch added for it and removed again (menu_live_rows.h) */
		{
			long n, row_count = child_count(mp_list), internet = 0, split = 0;

			for (n = 0; n < row_count; n++)
			{
				struct ui_widget_child_reference const *reference = &children_of(mp_list)[n];
				unsigned long conditions = (unsigned long)reference->flags & (MENU_SHOWN_MASK | MENU_DISABLED_MASK);
				short alternate = pc_menu_patch_row_alternate_description(mp_list, reference->widget_tag.index);

				if (conditions == MENU_DISABLED_INTERNET_OFF)
				{
					internet++;
					check(!strcmp(reference->name, "multiplayer_type_internet") && alternate == 5,
						"INTERNET is disabled by internet_off and shows description 5 (%s, %d)", reference->name, alternate);
				}
				else if (conditions == MENU_DISABLED_SPLIT_NEEDS_PAD)
				{
					split++;
					check(strstr(reference->name, "split") && alternate == 7,
						"the map's split row is disabled by split_needs_controller and shows description 7 (%s, %d)",
						reference->name, alternate);
				}
				else
					check(!conditions && alternate == NONE, "%s has no condition and no alternate (%lx, %d)",
						reference->name, conditions, alternate);
			}
			check(internet == 1 && split == 1, "one INTERNET row and one split row carry a condition (%ld, %ld)",
				internet, split);
			check(pc_menu_patch_row_alternate_description(mp_list, NONE) == NONE, "no row, no alternate");
		}
		check(frames[0].cache_block_index == NONE && frames[3].pixels_offset == 4000,
			"the map's frames are kept, to be loaded from their new place");
	}
	/* The profile editor auto-saves; Apple TV retains DELETE PROFILE. */
	{
		short const tops_keyboard[8] = { 78, 111, 144, 177, 210, 243, 276, 309 };
		short const tops_tvos[8] = { 78, 111, 144, 177, 210, 243, 276, 309 };
		short const descriptions_keyboard[8] = { 0, 1, 2, 3, 6, 7, 8, 9 };
		short const descriptions_tvos[8] = { 0, 1, 2, 3, 6, 7, 8, 9 };

		check_rows("profile edit", pe_list, tvos ? tops_tvos : tops_keyboard, 8);
		check_row_copy(pe_list, 4, "profile_item_video", "VIDEO", NONE, test_screen);
		for (short row = 0; row < child_count(pe_list); row++)
			check(strcmp(children_of(pe_list)[row].name, "save_changes_profile_item") != 0, "SAVE CHANGES is removed");
		if (tvos)
		{
			check_row_copy(pe_list, 7, "profile_item_delete", "DELETE PROFILE",
				function_lookup("request del player profile"), NONE);
		}
		check_descriptions("profile edit", pe_list, tvos ? descriptions_tvos : descriptions_keyboard);
		{
			struct ui_widget_definition const *panel = definition_of(definition_of(pe_list)->extended_description_widget.index);
			struct ui_widget_child_reference const *parts = panel->child_widgets.address;
			struct bitmap_group const *group = bitmap_group_get(definition_of(parts[1].widget_tag.index)->background_bitmap.index);
			struct bitmap_data const *frames = group->bitmaps.address;

			check(frames[8].pixels_offset == 3000 && frames[8].width == 302 &&
				frames[8].cache_block_index == NONE && frames[8].base_address == NULL,
				"NETWORK borrows the other list's bitmap and resets its texture cache");
			{
				short x, y, width, height;

				check(pc_menu_frame_placement(&frames[8], &x, &y, &width, &height) &&
					width == 460 && height == 230,
					"NETWORK keeps the borrowed frame's display size");
			}
		}
		check(child_top(pe_screen, 7) == (tvos ? 319 : 352), "the line moved down with the rows (%d)",
			child_top(pe_screen, 7));
		check(child_top(pe_screen, 3) == 353, "the profile's name stayed (right of the list, %d)", child_top(pe_screen, 3));
		check(child_top(pe_screen, 5) == 414 && child_top(pe_screen, 4) == 414 && child_top(pe_screen, 1) == 414,
			"the legend stayed at 414");
		check(definition_of(pe_screen)->child_widgets.count == 8, "the screen kept its eight children (%d)",
			(int)definition_of(pe_screen)->child_widgets.count);
		check(((struct ui_widget_child_reference const *)definition_of(pe_screen)->child_widgets.address)[2].widget_tag.index == pe_list,
			"the list kept its place among the screen's children");
	}
	/* a row taken out: those after it a row higher, with their own descriptions */
	{
		short const tops[3] = { 73, 103, 133 };
		short const descriptions[3] = { 0, 2, 3 };

		check_rows("settings", st_list, tops, 3);
		check_descriptions("settings", st_list, descriptions);
		check(child_top(st_screen, 1) == 170, "the line below moved up a row (%d)", child_top(st_screen, 1));
	}
	/* not made: the list that does not fit, the one the map has not got, the function there is none of */
	{
		short const tops[2] = { 330, 370 };
		short description;

		check_rows("overflow", ov_list, tops, 2);
		check(!pc_menu_patch_list_index(ov_list, NONE, &description), "the overflowing list is not patched");
		/* (a tall patch is worked out whole before it changes a row: one that fails leaves the map's rows alone) */
		{
			short const tall_tops[5] = { 300, 327, 354, 381, 408 };
			long row;

			check_rows("tall overflow", to_list, tall_tops, 5);
			check(!pc_menu_patch_list_index(to_list, NONE, &description), "the list too tall for its footer is not patched");
			for (row = 0; row < 5; row++)
			{
				struct ui_widget_definition const *definition = definition_of(to_rows[row]);

				check(definition->bounds.y1 - definition->bounds.y0 == 26,
					"a failed tall patch leaves the map's row its height (row %ld: %d)", row,
					definition->bounds.y1 - definition->bounds.y0);
				check(definition->background_bitmap.index == NONE, "a failed tall patch leaves the map's row its art (row %ld)", row);
				check(!pc_menu_row_tall(to_rows[row]) && pc_menu_meta(to_rows[row])->role == HALO_MENU_ROLE_NONE,
					"a failed tall patch says nothing of the map's row (row %ld)", row);
			}
		}
		check(pc_menu_meta(NONE)->title_strings == NONE && pc_menu_meta(to_rows[0])->title_strings == NONE,
			"a tag that is not a title has no title text");
		check(!pc_menu_patch_list_index(other_list, NONE, &description) && child_count(other_list) == 1,
			"the list whose row runs no function is not patched");
		check(!pc_menu_patch_list_index(mm_screen, NONE, &description), "a screen is not a patched list");
	}
	/* a row that is one of our widgets as it is: the widget itself, in its place, without a description; the ones
	that name no widget or a map's not made */
	{
		short const tops[3] = { 73, 103, 133 };
		short description = 0;
		long test_row = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\test_row");

		check_rows("adopt", ad_list, tops, 3);
		if (child_count(ad_list) < 3)
			return;
		check(children_of(ad_list)[2].widget_tag.index == test_row, "the adopted row is our widget, not a copy");
		check(!strcmp(children_of(ad_list)[2].name, "adopted"), "the adopted row is named so");
		check(pc_menu_patch_list_index(ad_list, children_of(ad_list)[2].widget_tag.index, &description) &&
			description == NONE, "the adopted row has no description (%d)", description);
		{
			struct string_list const *help = tag_get(UNICODE_STRING_LIST_TAG,
				definition_of(ad_text)->text_label_string_list.index);

			check(help->strings.count == 6 && string_is(help, 3, "map 3") && string_is(help, 4, "Help A") &&
				string_is(help, 5, "Help B"), "the adopted row's help strings follow the description's own (%ld)",
				help->strings.count);
		}
		{
			short help_line = 99, help_length = 99;

			/* (the help updater asks for a row's first line: the map's rows keep theirs, none for a row
			with no spinner; an added row's follows the description's own lines) */
			check(pc_menu_patch_row_help(ad_list, children_of(ad_list)[0].widget_tag.index, &help_line, &help_length) &&
				help_line == 0 && help_length == 0, "a map row with no spinner keeps line 0 and has no lines (%d, %d)",
				help_line, help_length);
			check(pc_menu_patch_row_help(ad_list, children_of(ad_list)[2].widget_tag.index, &help_line, &help_length) &&
				help_line == 4 && help_length == 2, "the adopted row's two help lines follow the description's own (%d, %d)",
				help_line, help_length);
			check(!pc_menu_patch_row_help(ad_other_list, NONE, &help_line, &help_length) && help_line == NONE,
				"a list no patch changed has no help lines of its own");
		}
		{
			short help_line = 99, help_length = 99;

			/* (the INVISIBLE PLAYERS case: a row with a spinner removed above it. The disc's updater summed the
			value counts of the rows above, which a removed row no longer adds; the patch's numbering does) */
			check(child_count(op_list) == 2, "the option list lost its first row (%ld)", child_count(op_list));
			check(pc_menu_patch_row_help(op_list, children_of(op_list)[0].widget_tag.index, &help_line, &help_length) &&
				help_line == 2 && help_length == 3,
				"the row after a removed spinner row keeps its first help line and its three values (%d, %d)",
				help_line, help_length);
			check(pc_menu_patch_row_help(op_list, children_of(op_list)[1].widget_tag.index, &help_line, &help_length) &&
				help_line == 5 && help_length == 2, "the last row keeps its first help line and its two values (%d, %d)",
				help_line, help_length);
		}
		{
			/* rows="tall": the map's own rows are made tall where they are, so everything that finds a row by its
			tag or its tag's name (the game's option handlers, the help numbering above) still finds it */
			long art = tag_loaded(BITMAP_GROUP_TAG, "pc\\xbox\\test_picture");
			long row;

			for (row = 0; row < 2 && child_count(op_list) == 2; row++)
			{
				struct ui_widget_child_reference const *placed = &children_of(op_list)[row];
				struct ui_widget_definition const *definition = definition_of(placed->widget_tag.index);
				struct ui_widget_child_reference const *parts = definition->child_widgets.address;

				check(placed->widget_tag.index == op_rows[row + 1], "a tall row keeps the map's tag (row %ld)", row);
				check(!strcmp(strrchr(tag_get_name(placed->widget_tag.index), '\\') + 1, row ? "op_third" : "op_second"),
					"a tall row keeps its tag's name (%s)", tag_get_name(placed->widget_tag.index));
				check(placed->vertical_offset == 73 + row * 39, "tall rows stand a standard pitch apart from the first row's place (%d)",
					placed->vertical_offset);
				check(definition->bounds.y1 - definition->bounds.y0 == 39, "a tall row is the standard tap band tall (%d)",
					definition->bounds.y1 - definition->bounds.y0);
				check(art != NONE && definition->background_bitmap.index == art, "a tall row draws the tall art");
				check(definition->child_widgets.count == 1 && parts[0].vertical_offset == 5,
					"a tall row's value moves down with it (%d)", parts[0].vertical_offset);
				check(pc_menu_row_tall(placed->widget_tag.index), "the engine is told the row is tall");
				check(pc_menu_meta(placed->widget_tag.index)->role == HALO_MENU_ROLE_ROW &&
					pc_menu_meta(placed->widget_tag.index)->tag_index == placed->widget_tag.index,
					"a tall row's record says it is a row");
				/* Bug class: a standard row's value drawn in whatever width the map gave its spinner. The rows share
				one value column: as wide as the widest value (5 letters of 8) and its margins, ending where the
				widest spinner ended (400). */
				{
					struct ui_widget_definition const *spinner = definition_of(parts[0].widget_tag.index);

					check(spinner->bounds.x1 - spinner->bounds.x0 == 40 + 2 * MENU_VALUE_MARGIN,
						"a tall row's value has the standard column's width (row %ld: %d)", row,
						spinner->bounds.x1 - spinner->bounds.x0);
					check(parts[0].horizontal_offset + spinner->bounds.x1 == 400,
						"tall rows' values end at one edge (row %ld: %d)", row,
						parts[0].horizontal_offset + spinner->bounds.x1);
				}
			}
			check(!pc_menu_row_tall(op_rows[0]), "a row the patch removed is not made tall");
			check(pc_menu_meta(op_rows[0])->tag_index == NONE && !pc_menu_meta(op_rows[0])->role &&
				!pc_menu_meta(NONE)->tall, "a tag the menus say nothing of has the record of nothing");
			check(!pc_menu_row_tall(children_of(ad_list)[0].widget_tag.index), "a list whose patch does not ask keeps its rows");
		}
		{
			/* rows="tall" row_kind="picture": the rows keep their tags and order, stand a standard pitch apart from
			the first row's place with the map's 22-unit gap kept, are the tap band tall, draw the tall art (the
			first the top art), and their text moves down by the kind's shift */
			long art = tag_loaded(BITMAP_GROUP_TAG, "pc\\xbox\\test_picture");
			long top_art = tag_loaded(BITMAP_GROUP_TAG, "pc\\xbox\\test_cached");
			short const tops[5] = { 78, 117, 156, 195, 256 };
			long row;

			check(child_count(pic_list) == 5, "the picture list has its four rows and the one added (%ld)",
				child_count(pic_list));
			for (row = 0; row < 5 && child_count(pic_list) == 5; row++)
			{
				struct ui_widget_child_reference const *placed = &children_of(pic_list)[row];
				struct ui_widget_definition const *definition = definition_of(placed->widget_tag.index);

				/* (the replaced and the added rows are copies of the map's, tall as well) */
				check((row == 1 || row == 2) != (placed->widget_tag.index == pic_rows[row < 2 ? row : row - 1]),
					"a tall picture row keeps the map's tag, a copy has its own (row %ld)", row);
				check(placed->vertical_offset + definition->bounds.y0 == tops[row],
					"a tall picture row stands where the pitch and the map's gap put it (row %ld: %d)", row,
					placed->vertical_offset + definition->bounds.y0);
				check(definition->bounds.y1 - definition->bounds.y0 == 39, "a tall picture row is the tap band tall (%d)",
					definition->bounds.y1 - definition->bounds.y0);
				check(definition->background_bitmap.index == (row ? art : top_art) && art != NONE && top_art != NONE,
					"a tall picture row draws the tall art, the first the top art (row %ld)", row);
				check(definition && definition->vertical_offset == 3 + MENU_PICTURE_ROW_SHIFT,
					"a tall picture row's text moves down by the kind's shift (%d)", definition->vertical_offset);
				check(pc_menu_row_tall(placed->widget_tag.index), "the engine is told the picture row is tall");
			}
			/* (the line, 9 above the last row, moved down 33 with it when a row was added, to 223 above it at 232,
			and follows it to 256: 57 in all) */
			check(children_of(pic_screen)[1].widget_tag.index == pic_line && children_of(pic_screen)[1].vertical_offset == 57,
				"a line in the gap between picture rows moves with the row below it (%d)",
				children_of(pic_screen)[1].vertical_offset);
		}
		check(!pc_menu_patch_list_index(ad_other_list, NONE, &description) && child_count(ad_other_list) == 1,
			"a row of a widget there is none of is not made");
		check(!pc_menu_patch_list_index(ad_map_list, NONE, &description) && child_count(ad_map_list) == 1,
			"a row of a map's widget is not made");
		check(!pc_menu_patch_list_index(ad_bitmap_list, NONE, &description) && child_count(ad_bitmap_list) == 1,
			"a row with a picture there is none of is not made");
	}
	/* the screen the engine opens after a network game: the Xbox look's lobby for every game, system link too (the
	disc's ENLISTED PLAYERS pregame is retired); the postgame map select stays the Xbox's */
	{
		char const *const pregame = "ui\\shell\\main_menu\\multiplayer_type_select\\connected\\pregame\\connected_pregame_screen";
		char const *const postgame = "ui\\shell\\main_menu\\multiplayer_type_select\\connected\\connected_map_select_postgame_wrapper";
		char const *const lobby = "pc\\xbox\\main_menu\\multiplayer_type_select\\lobby\\lobby_screen";
		int pad;

		for (pad = 0; pad < 2; pad++)
		{
			input_pad = pad;
			check(pc_menu_screen_open(NONE, pregame, TRUE) == tag_loaded(UI_WIDGET_DEFINITION_TAG, lobby) &&
				pc_menus_screen(postgame) == postgame,
				"every network game's pregame is the generated lobby whatever the input (pad %d)", pad);
		}
		input_pad = 1;
	}
	/* the tags: 2 for each row made or tried, the table trimmed to them, the tried ones empty */
	/* Eight widgets, four bitmaps (one declared the whole of a map's picture, one with a map's name that is not), spinner strings, the two PC description lists and the language file's two widgets and list (5 tags) precede patch tags. */
	/* (the last 2 rows: the picture list's copies, one replacing a row and one added) */
	/* (and the bar's screen: the screen, four glyphs, four captions, the three text captions' string lists and the
	X's strings list, and the glyphs' four bitmaps: 17 tags) */
	counted = 13 + 2 * (3 + (tvos ? 4 : 4) + 1 + 1 + 1 + 2 + 2) + 2 + 5 + 17;
	used = 13 + 2 * (3 + 4 + 1 + 2 + 2) + 2 + 5 + 17;
	check(table_count == map_count + used, "the table has the map's %ld tags and %ld of ours (%ld counted): %ld",
		map_count, used, counted, table_count);
	for (index = map_count; index < table_count; index++)
		empty += table[index].tag_index == NONE && table[index].group_tag == NONE;
	check(empty == 2, "the overflowing patch's two tags are empty (%ld)", empty);
	check(tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\patch\\multiplayer_type_internet") ==
		children_of(mp_list)[3].widget_tag.index, "a row's tag is named pc\\patch\\<name>");
	check(textures_made == 5, "five textures made, DIRECT LINK's picture and the bar's four glyphs (%ld)", textures_made);
}

/* A failed bitmap build must leave both map blocks and the sequence intact. */
static void check_panel_failure(void)
{
	struct patch_work *work = calloc(1, sizeof(*work));
	struct string_list_entry entry = { 0 };
	struct string_list strings = { 0 };
	struct bitmap_data frame = { 0 };
	struct bitmap_group group = { 0 };
	struct bitmap_group_sequence sequence = { 0 };

	strings.strings.address = &entry;
	strings.strings.count = 1;
	group.bitmaps.address = &frame;
	group.bitmaps.count = 1;
	sequence.bitmap_count = 1;
	work->panel.strings = &strings;
	work->panel.group = &group;
	work->panel.sequence = &sequence;
	work->panel.base = work->panel.frames = 1;
	work->added_count = 1;
	work->added_descriptions[0] = "New description";
	work->added_pictures[0] = "png:pictures/port/blank__0.png";
	reject_texture = TRUE;
	check(!patch_panel_write(work), "a failed bitmap build rejects the panel");
	reject_texture = FALSE;
	check(strings.strings.address == &entry && strings.strings.count == 1,
		"a failed bitmap build keeps the original string block");
	check(group.bitmaps.address == &frame && group.bitmaps.count == 1 && sequence.bitmap_count == 1,
		"a failed bitmap build keeps the original bitmap block and sequence");
	free(work);
}

/* ui.map's pictures that a frame asks to have saved in the cache (a game map's menus draw them from there): the one
that is not there yet is saved when the menus first draw, through the texture cache and the decoder, once; the one
that is there already is not (tools/test_menu_patches.py reads the PNG that is written) */
static long hardware_requests, art_extractions, picture_registrations;
static unsigned char extracted_pixels[300 * 300 * 4];
static char const extracted_resource[] = "resource";

void *_texture_cache_bitmap_get_hardware_format(struct bitmap_data *bitmap, boolean block, boolean load)
{
	(void)bitmap;
	check(block && load, "the picture is loaded and waited for");
	hardware_requests++;
	return (void *)extracted_resource;
}

/* (xbox_textures.c's: a picture is saved where it is not there, or an upscaled version has appeared since it was
saved from the original, which the probe says of upgrade.png) */
void halo_menus_picture_register(void const *hardware_format) { (void)hardware_format; picture_registrations++; }
void halo_menus_pictures_forget(void) {}

static int upgrade_stale = 1;

int halo_menus_art_needs_save(char const *cache_path)
{
	return !halo_menus_cache_exists(cache_path) || (upgrade_stale && !strcmp(cache_path, "cache/xbox/v1/upgrade.png"));
}

int halo_menus_art_extract(void const *hardware_format, char const *cache_path)
{
	long x, y;

	art_extractions++;
	for (y = 0; y < 300; y++)
		for (x = 0; x < 300; x++)
		{
			unsigned char *pixel = extracted_pixels + (y * 300 + x) * 4;

			pixel[0] = (unsigned char)x;
			pixel[1] = (unsigned char)y;
			pixel[2] = (unsigned char)(x ^ y);
			pixel[3] = 255;
		}
	return hardware_format == extracted_resource && halo_menus_cache_write_png(cache_path, extracted_pixels, 300, 300);
}

boolean menu_art_warm_wanted(char const *identity);
void menu_art_warm_finished(char const *identity);

/* a launch that skips the main menu warms the cache by loading ui.map once (main_menu_art_warm, main.c): asked only where a
picture frame's cache is missing or stale, never where every one is saved, and not again for a picture a warm could not
save from the same ui.map (the note names the picture and the ui.map's identity, so another picture or another ui.map
asks again). It runs at the end of check_extraction, after the pictures exist, and relies on upgrade.png's stale stub */
static void check_warm(void)
{
	char note[400];
	FILE *file;

	snprintf(note, sizeof(note), "%smenus/cache/xbox/v1/ui-warm-failed.key", folder);
	remove(note);
	check(menu_art_warm_wanted("b1 100"), "a stale cached picture asks for the ui.map warm");
	menu_art_warm_finished("b1 100");
	check(halo_menus_cache_exists("cache/xbox/v1/ui-warm-failed.key"), "a picture the warm could not save is recorded");
	check(!menu_art_warm_wanted("b1 100"), "a recorded failure is not retried at the next launch");
	check(menu_art_warm_wanted("b1 200"), "a ui.map that changed since the failure is tried again");
	/* (a different picture that is missing still warms: the note names only upgrade.png) */
	file = fopen(note, "wb");
	check(file != NULL, "the note is rewritten");
	if (file)
	{
		fputs("ui warm failed in ui.map b1 100\ncache/xbox/v1/other.png\n", file);
		fclose(file);
	}
	check(menu_art_warm_wanted("b1 100"), "a failure recorded for another picture does not stop this one's warm");
	remove(note);
	upgrade_stale = 0;
	check(!menu_art_warm_wanted("b1 100"), "no warm where every picture frame's cache is saved");
	menu_art_warm_finished("b1 100");
	check(!halo_menus_cache_exists("cache/xbox/v1/ui-warm-failed.key"), "a warm that saved everything records no failure");
	upgrade_stale = 1;
}

static void check_extraction(void)
{
	unsigned long levels = 0;

	check(menu_art_warm_wanted("b1 100"), "a missing cached picture asks for the ui.map warm before a game map loads");
	menu_art_texture(0, &levels);
	check(hardware_requests == 0 && art_extractions == 0, "texture resolution does not extract pictures");
	check(!halo_menus_cache_exists("cache/xbox/v1/extracted.png"), "the picture is not saved before the menu update");
	pc_menu_art_extract();
	check(hardware_requests == picture_registrations + 2 && art_extractions == 2,
		"menu pictures register their textures; only missing or upgraded cached pictures extract (%ld, %ld)",
		hardware_requests, art_extractions);
	check(halo_menus_cache_exists("cache/xbox/v1/extracted.png"), "the picture is saved");
	{
		char note[32];

		check(halo_menus_cache_write_note("cache/xbox/v1/extracted.png.key", "00ff 2 2 2 2\n") &&
			halo_menus_cache_read("cache/xbox/v1/extracted.png.key", note, sizeof(note) - 1) == 13, "a note is kept beside a picture");
	}
	pc_menu_art_extract();
	check(art_extractions == 2, "a picture is saved once");
	check(!halo_menus_cache_exists("../escape.png") && !halo_menus_cache_write_png("../escape.png",
		extracted_pixels, 1, 1), "nothing is written outside the menus folder");
	check_warm();
}

/* a frame's picture is its cache where the player's file is there and can be drawn, else its png, else nothing */
static void check_art(void)
{
	static unsigned long texture[2];
	unsigned long levels = 0, id = 100;
	char path[400];
	FILE *file;
	long index;
	struct { char const *art; unsigned int expected; char const *what; } const cases[] =
	{
		{ "cache/xbox/v1/there.png|xbox/art/shipped.png", 'C', "the player's cache is drawn before the shipped png" },
		{ "cache/xbox/v1/missing.png|xbox/art/shipped.png", 'S', "the shipped png is drawn where the cache is missing" },
		{ "cache/xbox/v1/broken.png|xbox/art/shipped.png", 'S', "the shipped png is drawn where the cache cannot be" },
		{ "cache/xbox/v1/missing.png|cache/xbox/v1/missing2.png", 0, "no picture is drawn where there is none" },
		{ "xbox/art/shipped.png", 'S', "a png alone is drawn" },
		{ "cache/xbox/v1/legacy.png|xbox/art/shipped.png", 'S', "an unversioned picture is ignored" },
		{ "../cache/xbox/v1/there.png|xbox/art/shipped.png", 'S', "a cache outside the menus folder is not read" },
	};

	snprintf(path, sizeof(path), "%smenus/cache/xbox/v1", folder);
	{
		char command[500];

		snprintf(command, sizeof(command), "mkdir -p '%s'", path);
		check(system(command) == 0, "the cache folder is made");
	}
	for (index = 0; index < 2; index++)
	{
		snprintf(path, sizeof(path), "%smenus/cache/xbox/v1/%s.png", folder, index ? "broken" : "there");
		file = fopen(path, "wb");
		check(file != NULL, "%s is written", path);
		if (file)
		{
			fputc(index ? 0 : 'C', file);
			fclose(file);
		}
	}
	snprintf(path, sizeof(path), "%smenus/cache/xbox/legacy.png", folder);
	file = fopen(path, "wb");
	check(file != NULL, "the old unversioned picture is written");
	if (file)
	{
		fputc('C', file);
		fclose(file);
	}
	for (index = 0; index < (long)(sizeof(cases) / sizeof(*cases)); index++)
	{
		texture[1] = id + index;
		halo_menus_art_register(texture, cases[index].art);
		check(menu_art_texture(id + index, &levels) == cases[index].expected, "%s", cases[index].what);
	}
	halo_menus_art_forget();
}

static struct halo_menu_widget const *language_widget_named(struct halo_menus const *menus, char const *name)
{
	long index;

	for (index = 0; menus && index < menus->widget_count; index++)
		if (!strcmp(menus->widgets[index].name, name))
			return &menus->widgets[index];
	return NULL;
}

static struct halo_menu_widget const *language_widget(struct halo_menus const *menus)
{
	return language_widget_named(menus, "lang/widget");
}

static char const *language_string(struct halo_menus const *menus, long index)
{
	long list;

	for (list = 0; menus && list < menus->string_list_count; list++)
		if (!strcmp(menus->string_lists[list].name, "lang/list") && index < menus->string_lists[list].count)
			return menus->strings[menus->string_lists[list].first + index];
	return NULL;
}

/* language-<name>: one language for the whole load (the first one is kept), checked against the inline English */
static void language_probe(char const *name)
{
	static struct halo_menu_translation const french[] =
		{ { "t.a", "Alpha un" }, { "t.hello", "Bonjour {name}\\nMonde" }, { "t.off", "NON" }, { "t.on", "OUI" } };
	static struct halo_menu_translation const missing[] = { { "t.a", "Alpha un" }, { "t.on", "OUI" } };
	static struct halo_menu_translation const unsorted[] = { { "t.b", "B" }, { "t.a", "A" } };
	struct halo_menus const *menus;
	struct halo_menu_widget const *widget, *list;
	int ok = 0;

	if (!strcmp(name, "xa")) language_name = "en-XA";
	else if (!strcmp(name, "unknown")) language_name = "fr";
	else if (!strcmp(name, "unknown-en")) language_name = "en";
	else if (!strcmp(name, "table")) halo_menus_use_language("fr", french, 4);
	else if (!strcmp(name, "missing")) halo_menus_use_language("fr", missing, 2);
	else if (!strcmp(name, "malformed")) halo_menus_use_language("fr", unsorted, 2);
	else if (!strcmp(name, "nulltable")) halo_menus_use_language("fr", NULL, 0);
	else if (!strcmp(name, "pipes"))
	{
		char path[400];
		FILE *file;

		snprintf(path, sizeof(path), "mkdir -p '%smenus/sources'", folder);
		check(system(path) == 0, "the folder is made");
		snprintf(path, sizeof(path), "%smenus/sources/language.xml", folder);
		file = fopen(path, "w");
		check(file != NULL, "the mismatched pipe list is written");
		if (file)
		{
			fputs(language_bad_xml, file);
			fclose(file);
		}
		{
			struct halo_menus const *loaded = halo_menus_load();
			struct halo_menu_widget const *bad = loaded ? language_widget_named(loaded, "lang/bad") : NULL;

			check(loaded != NULL, "a pipe-count mismatch does not fail the files");
			check(bad != NULL && bad->strings && !strcmp(bad->strings, "A|B"), "a mismatched list keeps its inline text");
			check(loaded && language_widget_named(loaded, "lang/ok") != NULL, "the other widgets still load");
		}
		remove(path);
		printf("menu patch probe %s (language-%s)\n", failures ? "FAILED" : "passed", name);
		return;
	}
	menus = halo_menus_load();
	widget = language_widget(menus);
	list = language_widget_named(menus, "lang/list_widget");
	check(widget != NULL && list != NULL && language_string(menus, 1) != NULL, "the language file loads");
	if (!widget || !list || !language_string(menus, 1))
		return;
	check(!strcmp(language_string(menus, 1), "Plain"), "a string without an ID is inline text");
	if (!strcmp(name, "xa"))
	{
		check(!strcmp(language_string(menus, 0), "[AAlphaa oonee--]"), "en-XA brackets, doubles vowels and lengthens: %s",
			language_string(menus, 0));
		check(!strncmp(widget->text, "[Heelloo {name}\\nWoorld-", 22) && strstr(widget->text, "{name}\\n") && strchr(widget->text, '['),
			"en-XA keeps placeholders and the \\n code: %s", widget->text);
		check(!strcmp(list->strings, "[OOFF-]|[OON]"), "en-XA strings: %s", list->strings);
		check(strchr(list->strings, '|') != NULL, "en-XA keeps the | separator: %s", list->strings);
	}
	else if (!strcmp(name, "table"))
	{
		check(!strcmp(language_string(menus, 0), "Alpha un"), "a table replaces a string");
		check(!strcmp(widget->text, "Bonjour {name}\\nMonde"), "a table replaces widget text: %s", widget->text);
		check(!strcmp(list->strings, "NON|OUI"), "a table replaces a pipe list entry by entry: %s", list->strings);
	}
	else if (!strcmp(name, "missing"))
	{
		check(!strcmp(language_string(menus, 0), "Alpha un"), "a present ID is translated");
		check(!strcmp(widget->text, "Hello {name}\\nWorld"), "a missing ID keeps its inline English: %s", widget->text);
		check(!strcmp(list->strings, "OFF|OUI"), "a missing entry in a list keeps its English: %s", list->strings);
	}
	else
	{
		ok = 1;
		check(!strcmp(language_string(menus, 0), "Alpha one"), "English text is unchanged: %s", language_string(menus, 0));
		check(!strcmp(widget->text, "Hello {name}\\nWorld"), "English widget text is unchanged: %s", widget->text);
		check(!strcmp(list->strings, "OFF|ON"), "English list is unchanged: %s", list->strings);
	}
	(void)ok;
	printf("menu patch probe %s (language-%s)\n", failures ? "FAILED" : "passed", name);
}

/* halo_menu_frame.h: where a frame is drawn and what part of its picture shows, for every kind of frame the menus
have. Bounds and texels are x0, y0, x1, y1. */
static void check_frame_quad(void)
{
	static const struct
	{
		char const *what;
		struct halo_menu_frame_place place;
		short bitmap_width, bitmap_height;
		int tall;
		struct halo_menu_frame_rect widget, bounds, texels;
		int shown;
	} cases[] =
	{
		/* a frame the menus leave alone: one texel to a unit from the picture's corner, the widget's own rectangle */
		{ "an unplaced frame", { FALSE, 0, 0, 0, 0 }, 256, 64, FALSE,
			{ 40, 100, 240, 128 }, { 40, 100, 240, 128 }, { 0, 0, 200, 28 }, TRUE },
		/* in a tall row (already cut to the 36 units of art): the picture's whole height all the same */
		{ "an unplaced tall frame", { FALSE, 0, 0, 0, 0 }, 256, 44, TRUE,
			{ 40, 100, 296, 136 }, { 40, 100, 296, 144 }, { 0, 0, 256, 44 }, TRUE },
		/* a 256x128 picture drawn at 512x48: all of it, over the frame's height */
		{ "a placed tall frame", { TRUE, 0, 0, 512, 48 }, 256, 128, TRUE,
			{ 40, 100, 552, 136 }, { 40, 100, 552, 148 }, { 0, 0, 256, 128 }, TRUE },
		/* the picture starts a unit above the row: the quad starts at the row's top, the picture a unit in */
		{ "a negative y", { TRUE, 0, -1, 512, 48 }, 256, 128, TRUE,
			{ 40, 100, 552, 136 }, { 40, 100, 552, 147 }, { 0, 3, 256, 128 }, TRUE },
		/* a banner cut from the middle of a taller picture: the widget's rectangle, the picture 47 units in */
		{ "a banner", { TRUE, 0, -47, 541, 271 }, 256, 128, FALSE,
			{ 300, 80, 600, 220 }, { 300, 80, 600, 220 }, { 0, 22, 142, 88 }, TRUE },
		/* a positive place starts the quad lower and further right, the picture from its corner */
		{ "a positive place", { TRUE, 10, 20, 100, 50 }, 200, 100, FALSE,
			{ 0, 0, 110, 70 }, { 10, 20, 110, 70 }, { 0, 0, 200, 100 }, TRUE },
		/* a nonzero origin both ways, and a widget smaller than what is left of the picture */
		{ "a nonzero origin", { TRUE, -30, -10, 120, 60 }, 240, 120, FALSE,
			{ 5, 5, 65, 35 }, { 5, 5, 65, 35 }, { 60, 20, 180, 80 }, TRUE },
		/* a place past the widget's far edge leaves nothing to draw */
		{ "a frame placed past its widget", { TRUE, 0, 40, 100, 50 }, 200, 100, FALSE,
			{ 0, 0, 100, 30 }, { 0, 40, 100, 30 }, { 0, 0, 200, -20 }, FALSE },
	};
	unsigned long index;

	for (index = 0; index < sizeof(cases) / sizeof(*cases); index++)
	{
		struct halo_menu_frame_rect bounds = cases[index].widget, texels = { -1, -1, -1, -1 };
		int shown = halo_menu_frame_quad(&cases[index].place, cases[index].bitmap_width, cases[index].bitmap_height,
			cases[index].tall, &bounds, &texels);

		check(shown == cases[index].shown, "%s is %s", cases[index].what, cases[index].shown ? "shown" : "not shown");
		check(!memcmp(&bounds, &cases[index].bounds, sizeof(bounds)), "%s is drawn at %d,%d to %d,%d (%d,%d to %d,%d)",
			cases[index].what, cases[index].bounds.x0, cases[index].bounds.y0, cases[index].bounds.x1,
			cases[index].bounds.y1, bounds.x0, bounds.y0, bounds.x1, bounds.y1);
		if (cases[index].shown)
			check(!memcmp(&texels, &cases[index].texels, sizeof(texels)), "%s shows texels %d,%d to %d,%d (%d,%d to %d,%d)",
				cases[index].what, cases[index].texels.x0, cases[index].texels.y0, cases[index].texels.x1,
				cases[index].texels.y1, texels.x0, texels.y0, texels.x1, texels.y1);
	}
}

/* a picture shown cropped to its box (halo_menu_picture_cover): whatever the picture's and the box's shapes, the
part shown is inside the picture, centered, has the box's shape to within a texel, and spans the picture one way:
nothing is stretched and no more is cut than the shape needs */
static void check_picture_cover(void)
{
	static short const pictures[][2] = { { 140, 114 }, { 512, 256 }, { 256, 128 }, { 100, 100 }, { 64, 300 }, { 1, 1 } };
	static short const boxes[][2] = { { 130, 96 }, { 96, 130 }, { 200, 100 }, { 50, 50 }, { 640, 9 }, { 1, 1 } };
	struct halo_menu_frame_rect part;
	unsigned long picture, box;

	for (picture = 0; picture < sizeof(pictures) / sizeof(*pictures); picture++)
	{
		for (box = 0; box < sizeof(boxes) / sizeof(*boxes); box++)
		{
			short sw = pictures[picture][0], sh = pictures[picture][1], w = boxes[box][0], h = boxes[box][1];
			int shown = halo_menu_picture_cover(sw, sh, w, h, &part);
			long pw = part.x1 - part.x0, ph = part.y1 - part.y0;

			check(shown && part.x0 >= 0 && part.y0 >= 0 && part.x1 <= sw && part.y1 <= sh,
				"a %dx%d picture's part for a %dx%d box is inside it", sw, sh, w, h);
			check(pw == sw || ph == sh, "a %dx%d picture spans a %dx%d box one way", sw, sh, w, h);
			check(labs(part.x0 - (sw - part.x1)) <= 1 && labs(part.y0 - (sh - part.y1)) <= 1,
				"a %dx%d picture is cut evenly for a %dx%d box", sw, sh, w, h);
			/* (the part's shape is the box's: its width within a texel of height * w / h, or the other way) */
			check(pw == 1 || ph == 1 || labs(pw * h - ph * w) <= (pw == sw ? w : h),
				"a %dx%d picture keeps a %dx%d box's shape (%ldx%ld)", sw, sh, w, h, pw, ph);
		}
	}
	check(!halo_menu_picture_cover(0, 10, 10, 10, &part) && !halo_menu_picture_cover(10, 10, 10, 0, &part),
		"a picture or a box of no size shows nothing");
}

/* mode "quads": for each line of standard input, `name placed x y width height bitmap_width bitmap_height
row_width row_art`, the quad halo_menu_frame_quad gives that frame in a tall row at 0,0 (`row_art` units of art
high, as ui_widget.c cuts it before the call): `name shown bounds(x0 y0 x1 y1) texels(x0 y0 x1 y1)`. The menus'
row checks (tools/test_menu_row_bands.py) feed it every shipped tall-row frame. */
static void quads_probe(void)
{
	char name[256];
	int placed, x, y, width, height, bitmap_width, bitmap_height, row_width, row_art;

	while (scanf("%255s %d %d %d %d %d %d %d %d %d", name, &placed, &x, &y, &width, &height, &bitmap_width,
		&bitmap_height, &row_width, &row_art) == 10)
	{
		struct halo_menu_frame_place place = { placed, (short)x, (short)y, (short)width, (short)height };
		struct halo_menu_frame_rect bounds = { 0, 0, (short)row_width, (short)row_art }, texels = { 0, 0, 0, 0 };
		int shown = halo_menu_frame_quad(&place, (short)bitmap_width, (short)bitmap_height, TRUE, &bounds, &texels);

		printf("%s %d %d %d %d %d %d %d %d %d\n", name, shown, bounds.x0, bounds.y0, bounds.x1, bounds.y1,
			texels.x0, texels.y0, texels.x1, texels.y1);
	}
}

/* every screen the menus declare a back scope for, which this map has, resolves to that scope at run time (the engine
reads it through pc_menu_meta: a screen left at the default would draw the BACK chevron on the pause menu) */
static long check_declared_backs(char const *where)
{
	struct halo_menus const *menus = halo_menus_load();
	long index, resolved = 0;

	check(menus != NULL && menus->back_count > 0, "%s: the menus declare back scopes", where);
	for (index = 0; menus && index < menus->back_count; index++)
	{
		struct halo_menu_back_screen const *back = &menus->backs[index];
		long tag = strchr(back->screen, '\\') ? tag_loaded(UI_WIDGET_DEFINITION_TAG, back->screen) : NONE;
		int expected = back->scope;

		if (tag == NONE)
			continue;
		resolved++;
		check(pc_menu_meta(tag)->back == expected, "%s: %s runs at its declared back scope (%d, wanted %d)", where,
			back->screen, pc_menu_meta(tag)->back, expected);
	}
	return resolved;
}

int main(int argc, char **argv)
{
	snprintf(mode, sizeof(mode), "%s", argc > 1 ? argv[1] : "apple");
	snprintf(folder, sizeof(folder), "%s/", argc > 2 ? argv[2] : "/nonexistent");
	if (!strcmp(mode, "quads"))
	{
		quads_probe();
		return 0;
	}
	check_frame_quad();
	check_picture_cover();
	if (!strncmp(mode, "language-", 9))
	{
		language_probe(mode + 9);
		return failures != 0;
	}
	setenv("HALO_HOST_TVOS", !strcmp(mode, "tvos") ? "1" : "0", 1);
	setenv("HALO_HOST_KEYBOARD", !strcmp(mode, "tvos") ? "0" : "1", 1);
	if (!strcmp(mode, "bad"))
	{
		char path[400];
		FILE *file;

		snprintf(path, sizeof(path), "%smenus/xbox/patches.xml", folder);
		file = fopen(path, "w");
		check(file != NULL, "the malformed patch is written to %s", path);
		if (file)
		{
			fputs(bad_xml, file);
			fclose(file);
		}
	}
	if (strcmp(mode, "bad"))
	{
		char path[400];
		FILE *file;

		snprintf(path, sizeof(path), "mkdir -p '%smenus/cache/xbox/v1'", folder);
		check(system(path) == 0, "the cache folder is made");
		snprintf(path, sizeof(path), "%smenus/cache/xbox/v1/extracted.png", folder);
		remove(path);
		snprintf(path, sizeof(path), "%smenus/cache/xbox/v1/present.png", folder);
		file = fopen(path, "wb");
		check(file != NULL, "%s is written", path);
		if (file)
			fclose(file);
		snprintf(path, sizeof(path), "%smenus/cache/xbox/v1/upgrade.png", folder);
		file = fopen(path, "wb");
		if (file)
		{
			fputs("saved from the original", file);
			fclose(file);
		}
	}
	map_build();
	menu_tags_loaded("ui");
	if (!strcmp(mode, "bad"))
	{
		check(!menu_tags.loaded && table == map_table && table_count == map_count,
			"a malformed patch fails the files: nothing is added");
	}
	else
	{
		check(menu_tags.loaded, "the menus loaded");
		check(check_declared_backs("built menus") > 0, "built menus: a declared screen is in the map");
		{
			long tag = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\test_spinner");
			struct ui_widget_definition *definition = tag_get(UI_WIDGET_DEFINITION_TAG, tag);
			struct ui_widget_event_handler_reference *handlers = definition->event_handlers.address;
			short events[] = { 24, 10, 11, 18, 19 };
			long i, changed = PC_MENU_FUNCTION_BASE + name_index("port setting changed", port_function_names,
				NUMBEROF(port_function_names));

			check(definition->event_handlers.count == 5, "spinner loads once and saves on four direction events");
			for (i = 0; i < definition->event_handlers.count && i < 5; i++)
				check(handlers[i].event_type == events[i] &&
					(i == 0 || handlers[i].function == changed), "spinner direction handler resolves");
			tag = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\test_screen");
			definition = tag_get(UI_WIDGET_DEFINITION_TAG, tag);
			handlers = definition->event_handlers.address;
			check(definition->event_handlers.count == 2 && handlers[0].event_type == 2 &&
				handlers[0].function == PC_MENU_FUNCTION_BASE + name_index("port settings defaults apply", port_function_names,
					NUMBEROF(port_function_names)), "X defaults resolves without a SAVE item");
			check(handlers[1].event_type == 25 && handlers[1].function == PC_MENU_FUNCTION_BASE +
				name_index("port settings close", port_function_names, NUMBEROF(port_function_names)),
				"Video applies when deleted");
		}
		if (menu_tags.loaded)
			check_apple(!strcmp(mode, "tvos"));
		{
			long xbox = tag_loaded(UI_WIDGET_DEFINITION_TAG, MM "main_menu");
			long open = xbox;
			input_pad = 0;
			check(pc_menu_screen_open(open, NULL, TRUE) == xbox, "keyboard and mouse keep the game's main menu");
			input_pad = 1;
			check(pc_menu_screen_open(open, NULL, TRUE) == xbox, "a controller keeps the game's main menu");
			check(pc_menu_screen_open(mp_screen, NULL, TRUE) == mp_screen, "a screen with no counterpart opens itself");
			input_pad = 0;
			/* BACK reopens the screen below by name: from a settings page opened in the profile's page, BACK must land on
			the profile's page (itself), not the hub the always-redirect sends a fresh open to */
			{
				long hub = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\settings\\settings_screen");
				long video = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\settings\\video_settings\\video_settings_screen");
				long main_menu = tag_loaded(UI_WIDGET_DEFINITION_TAG, MM "main_menu");

				check(hub != NONE && video != NONE && pe_screen != NONE, "the hub walk's screens are in the map");
				pc_menu_screen_open(main_menu, NULL, TRUE);
				check(pc_menu_screen_open(pe_screen, NULL, TRUE) == hub, "the profile page opened from the main menu is the hub");
				check(pc_menu_screen_open(hub, NULL, TRUE) == hub, "the hub opens as itself");
				check(pc_menu_screen_open(pe_screen, NULL, TRUE) == pe_screen, "the profile page opened from the hub is itself");
				check(pc_menu_screen_open(video, NULL, TRUE) == video, "a settings page opens as itself");
				check(pc_menu_screen_open(pe_screen, NULL, TRUE) == pe_screen, "BACK from a settings page opens the profile page, not the hub");
				check(pc_menu_screen_open(hub, NULL, TRUE) == hub, "BACK from the profile page opens the hub");
				pc_menu_screen_open(main_menu, NULL, TRUE);
				check(pc_menu_screen_open(pe_screen, NULL, TRUE) == hub, "the main menu ends the hub flow");
			}
			input_keyboard = 0;
			pc_menu_screen_open(xbox, NULL, TRUE);
			{
				struct string_list *list = tag_get(UNICODE_STRING_LIST_TAG,
					tag_loaded(UNICODE_STRING_LIST_TAG, "pc\\xbox\\main_menu\\settings_select\\player_setup\\player_profile_edit\\profile_edit_descriptions"));
				check(string_is(list, 0, "Rename this profile using\\nthe virtual keyboard.\\n\\nCurrent Profile:"),
					"keyboard removal changes the next screen's description");
				struct string_list *gametype = tag_get(UNICODE_STRING_LIST_TAG,
					tag_loaded(UNICODE_STRING_LIST_TAG, "pc\\xbox\\main_menu\\settings_select\\multiplayer_setup\\playlist_edit\\playlist_edit_list_extended_dsc_text"));
				check(string_is(gametype, 0, "Rename this gametype using\\nthe virtual keyboard.\\n\\nThis gametype:"),
					"virtual keyboard caption keeps the gametype label on the fourth line");
				input_keyboard = 1;
				pc_menu_screen_open(xbox, NULL, TRUE);
				check(string_is(list, 0, "Rename this profile with your\\nkeyboard.\\n\\nCurrent Profile:"),
					"keyboard attachment changes the next screen's description");
				check(string_is(gametype, 0, "Rename this gametype with\\nyour keyboard.\\n\\nThis gametype:"),
					"hardware keyboard caption wraps inside the panel and keeps the label line");
			}
		}
		{
			struct ui_widget_definition *tile = tag_get(UI_WIDGET_DEFINITION_TAG,
				tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\test_map_tile"));
			check(tile && tile->background_bitmap.index == tag_loaded(BITMAP_GROUP_TAG, "ui\\shell\\bitmaps\\probe_grafix"),
				"a bitmap declared whole draws the map's whole bitmap");
			tile = tag_get(UI_WIDGET_DEFINITION_TAG,
				tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\test_map_one_frame"));
			check(tile && tile->background_bitmap.index != NONE &&
				tile->background_bitmap.index != tag_loaded(BITMAP_GROUP_TAG, "ui\\shell\\bitmaps\\probe_grafix"),
				"a bitmap not declared whole keeps its one frame, whatever its name");
			/* what the menus' files say of a strip and of a picture shown cropped reaches the engine as menu meta,
			and a widget they say nothing of has neither */
			{
				long tile_tag = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\test_map_tile");
				long strip_tag = tag_loaded(UI_WIDGET_DEFINITION_TAG, "pc\\xbox\\test_strip");

				check(pc_menu_meta(strip_tag)->strip && !pc_menu_meta(tile_tag)->strip && !pc_menu_meta(NONE)->strip,
					"strip=\"fade\" marks its widget, and no other, a strip");
				check(pc_menu_meta(tile_tag)->picture_width == 140 && pc_menu_meta(tile_tag)->picture_height == 114 &&
					!pc_menu_meta(strip_tag)->picture_width && !pc_menu_meta(NONE)->picture_height,
					"picture_width and picture_height reach the picture's widget, and no other");
			}
		}
		check_panel_failure();
		check_extraction();
		check_art();
		menu_tags_unloaded();
		check(table == map_table && table_count == map_count, "the map's own table is back after unloading");
		/* a campaign map has no multiplayer collection, so its menus are not built: the declared scopes still hold */
		menu_tags_loaded("a10");
		check(!menu_tags.loaded, "a campaign map's menus are not built");
		check(check_declared_backs("campaign map") > 0, "campaign map: a declared screen is in the map");
		menu_tags_unloaded();
		check(menu_tags.meta_count == 0, "a campaign map's declared scopes are released with it");
	}
	printf("%s (%s)\n", failures ? "menu patch probe FAILED" : "menu patch probe passed", mode);
	return failures != 0;
}
