"""A menu row that waits on a device or a setting: one declared condition, never the row's name.

`shown_when` and `disabled_when` (port/linux/include/menu_live_rows.h) are flags on the child reference a row is made
from. The menu reader takes only the header's words, `menu_tags.c` writes the flags, `ui_widget.c` walks a list's
instances against its references to find each row's, and `menu_functions.c` answers every question about a row from
them: whether it shows, whether it is gray, whether a press is refused, and which panel it shows.

Bug class: a row's state decided by its widget name (`strstr(name, "multiplayer_type_internet")`) or by a snapshot
taken when the menus were read. A renamed row silently stopped being gray, each new row needed another name test in
four places, and a device connected later never got its row. The tests here hold the class, not the two rows that
use it today: every row of every shipped menu that declares a condition, and the real C code run over stand-in lists.
"""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402
import xbox_menus  # noqa: E402

HEADER = ROOT / "port/linux/include/menu_live_rows.h"
UI_WIDGET = ROOT / "source/interface/ui_widget.c"
MENU_FUNCTIONS = ROOT / "port/linux/game/menu_functions.c"
DATA_INPUTS = ROOT / "source/interface/ui_widget_game_data_input_functions.c"
MENUS = ROOT / "port/assets/menus"


def header_words(function):
    """the words a flag function of the header answers, in its order"""
    return tuple(re.findall(r'strcmp\(word, "(\w+)"\)', probe_source.function(HEADER, function)))


def header_flags(function):
    """the flags a flag function of the header answers with, in its words' order"""
    return re.findall(r"\b(MENU_(?:SHOWN|DISABLED)_\w+)", probe_source.body(HEADER, function))


def value(path, name):
    """a `#define name 0x...UL` of a file, as a number"""
    return int(probe_source.macro(path, name).split()[2].rstrip("UL"), 16)


# ---------- one table of words

def test_the_generator_and_the_header_have_the_same_words():
    assert header_words("menu_shown_when_flag") == xbox_menus.ROW_CONDITIONS["shown_when"]
    assert header_words("menu_disabled_when_flag") == xbox_menus.ROW_CONDITIONS["disabled_when"]


def test_the_reader_and_the_readme_name_every_word():
    readme = (MENUS / "README.md").read_text()
    for key, macro in (("shown_when", "MENU_SHOWN_WORDS"), ("disabled_when", "MENU_DISABLED_WORDS")):
        said = probe_source.macro(HEADER, macro)
        row = next(line for line in readme.splitlines() if line.startswith(f"| `{key}` |"))
        for word in xbox_menus.ROW_CONDITIONS[key]:
            assert f'\\"{word}\\"' in said, (macro, word)
            assert f"`{word}`" in row, (key, word)


def test_every_flag_is_one_bit_inside_its_mask_and_the_engine_has_the_same_masks():
    shown = [value(HEADER, name) for name in header_flags("menu_shown_when_flag")]
    disabled = [value(HEADER, name) for name in header_flags("menu_disabled_when_flag")]
    disabled.append(value(HEADER, "MENU_DISABLED_UNKNOWN"))
    assert len(shown) == len(xbox_menus.ROW_CONDITIONS["shown_when"])
    assert len(disabled) == len(xbox_menus.ROW_CONDITIONS["disabled_when"]) + 1
    for flag in shown:
        assert bin(flag).count("1") == 1 and flag & value(HEADER, "MENU_SHOWN_MASK") == flag
    for flag in disabled:
        assert bin(flag).count("1") == 1 and flag & value(HEADER, "MENU_DISABLED_MASK") == flag
    assert len(set(shown + disabled)) == len(shown + disabled)
    # (bit 0 is the game's own child flag and bit 31 is rows_pack's mark while it packs)
    both = value(HEADER, "MENU_SHOWN_MASK") | value(HEADER, "MENU_DISABLED_MASK")
    assert not both & 0x80000001
    assert value(UI_WIDGET, "UI_WIDGET_PORT_ROW_CONDITION_MASK") == both
    assert value(UI_WIDGET, "UI_WIDGET_PORT_ROW_DISABLED_UNKNOWN") == value(HEADER, "MENU_DISABLED_UNKNOWN")


def test_the_generator_refuses_a_word_the_header_does_not_have():
    parent = ET.Element("patch")
    for call in (lambda: xbox_menus.patch_row(parent, name="row", disabled_when="no_internet"),
                 lambda: xbox_menus.patch_row(parent, "disable", child="row", when="keyboard"),
                 lambda: xbox_menus.child(parent, "row", shown_when="internet_off"),
                 lambda: xbox_menus.child(parent, "row", disabled_when="touch")):
        try:
            call()
        except AssertionError:
            continue
        raise AssertionError("a condition word that is not in ROW_CONDITIONS was accepted")


# ---------- every shipped row that declares a condition

def shipped_documents():
    return [(path, ET.parse(path).getroot()) for path in sorted((MENUS / "xbox").glob("*.xml"))]


def test_every_shipped_condition_is_a_known_word_on_an_element_that_takes_it():
    found = 0
    for path, root in shipped_documents():
        for element in root.iter():
            for attribute, key in (("shown_when", "shown_when"), ("disabled_when", "disabled_when"), ("when", "disabled_when")):
                word = element.get(attribute)
                if word is None:
                    continue
                found += 1
                assert word in xbox_menus.ROW_CONDITIONS[key], (path.name, element.tag, attribute, word)
                allowed = {"shown_when": ("child",), "disabled_when": ("child", "row"), "when": ("disable",)}[attribute]
                assert element.tag in allowed, (path.name, element.tag, attribute)
    assert found >= 2, "INTERNET and SPLIT SCREEN declare their conditions"


def test_every_disabled_patch_row_names_an_alternate_its_patch_adds_and_removes():
    """The panel a disabled row shows is a row of the same patch, added for its text and picture and removed again.
    The builder fails a patch whose alternate was never removed; this holds the shipped files to the same rule."""
    checked = 0
    for path, root in shipped_documents():
        for patch in root.iter("patch"):
            added = {row.get("name") for row in patch.findall("row")}
            removed = {row.get("child") for row in patch.findall("remove")}
            for row in list(patch.findall("row")) + list(patch.findall("disable")):
                if row.get("disabled_when") is None and row.tag != "disable":
                    assert row.get("alternate") is None, (path.name, row.get("name"))
                    continue
                checked += 1
                alternate = row.get("alternate")
                assert alternate, (path.name, row.attrib, "a disabled row says why in its panel")
                assert alternate in added and alternate in removed, (path.name, alternate)
    assert checked >= 2


# ---------- no row is found by its name

def test_the_helpers_that_found_a_row_by_its_name_are_gone():
    """The probe below is the stronger half: its stand-in widget has no `name` member, so the functions that answer
    for a row (shown, gray, refused, alternate panel) do not build there if one of them reads a name again."""
    for retired in ("internet_item_off", "split_item_off", "pc_menu_patch_list_last_description"):
        for path in (MENU_FUNCTIONS, DATA_INPUTS, UI_WIDGET, ROOT / "port/linux/game/menu_tags.c"):
            assert retired not in path.read_text(), (retired, path.name)


def test_the_window_and_the_conditions_take_their_references_from_the_same_walk():
    probe_source.assert_reaches(UI_WIDGET, "column_list_window_begin", "column_list_next_reference(", depth=1)
    probe_source.assert_reaches(UI_WIDGET, "ui_widget_port_list_row_flags", "column_list_next_reference(", depth=1)


# ---------- the real code over stand-in lists

PREAMBLE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "menu_live_rows.h"
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define WINDOW_MAXIMUM_ROWS 64
#define LIVE_ROWS_MAXIMUM 64
typedef int boolean;
enum { _ui_widget_type_container = 0, _ui_widget_type_column_list = 3 };  /* (the engine's own numbers) */
struct tag_reference { long index; };
struct ui_widget_child_reference { struct tag_reference widget_tag; long flags; };
struct ui_widget_definition { struct { long count; void *address; } child_widgets; };
struct widget_instance
{
	int type, visible;
	long definition_tag_index;
	struct widget_instance *child, *next, *previous, *parent, *focused_child;
	struct { struct { struct widget_instance *extended_description; short selected_index; } list; } parameters;
};
static struct ui_widget_definition *definition_of;
static struct ui_widget_definition *ui_widget_definition_get(long tag) { (void)tag; return definition_of; }
static int development;
int host_development_hooks(void) { return development; } /* fake: the probe chooses a development or a release build */
void platform_log(char const *format, ...) { (void)format; } /* fake: the probe links no shared stubs */
#define match_vhalt(file, line, text) do { printf("HALT %s\n", text); exit(3); } while (0)
static int keyboard_answer, controller_answer, online_answer = 1, split_needs_pad_answer, touch_device;
int platform_menu_keyboard(void) { return keyboard_answer; } /* fake: the probe connects and removes the keyboard */
boolean menu_controller_connected(void) { return controller_answer; } /* fake: the probe connects and removes the controller */
static boolean config_boolean(char const *name) { (void)name; return online_answer; } /* fake: the probe switches network.online */
boolean menu_split_screen_needs_controller(void) { return split_needs_pad_answer; } /* fake: the probe says whether a phone lacks a pad */
static short alternate_answer = NONE;
static int patched_list_answer;
boolean pc_menu_patch_list_index(long list_tag, long row_tag, short *description) /* fake: the probe says whether a patch changed the list */
{ (void)list_tag; (void)row_tag; *description = NONE; return patched_list_answer; }
short pc_menu_patch_row_alternate_description(long list_tag, long row_tag) /* fake: the alternate the patch named */
{ (void)list_tag; (void)row_tag; return alternate_answer; }
static int halo_host_flag(char const *name) { (void)name; return !touch_device; } /* fake: an Apple TV or a Mac unless the probe says a phone */
static int halo_host_visionos(void) { return 0; } /* fake: never a headset */
struct list_detail_kind;
struct widget_instance;
static struct list_detail_kind const *list_detail_kind_row(struct widget_instance *widget) { (void)widget; return NULL; } /* fake: no list-and-detail screen here */
static boolean list_detail_row_unavailable(struct list_detail_kind const *kind, struct widget_instance *widget) { (void)kind; (void)widget; return FALSE; } /* fake: never reached, as no row has a kind */
unsigned long ui_widget_port_row_flags(struct widget_instance const *row);
short ui_widget_port_list_row_flags(struct widget_instance const *list, unsigned long *flags, short maximum);
'''

HARNESS = r'''
static struct widget_instance rows[6], list;
static struct ui_widget_child_reference references[8];
static void build(unsigned long const *flags, int count)
{
	static struct ui_widget_definition definition;
	int index;

	memset(&list, 0, sizeof(list));
	memset(references, 0, sizeof(references));
	list.type = _ui_widget_type_column_list;
	for (index = 0; index < count; index++)
	{
		memset(&rows[index], 0, sizeof(rows[index]));
		rows[index].type = _ui_widget_type_container;
		rows[index].visible = TRUE;
		rows[index].definition_tag_index = 10 + index;
		rows[index].parent = &list;
		rows[index].next = index + 1 < count ? &rows[index + 1] : NULL;
		rows[index].previous = index ? &rows[index - 1] : NULL;
		references[index].widget_tag.index = 10 + index;
		/* (bit 0 is the game's own flag on a reference: the conditions are read apart from it) */
		references[index].flags = (long)(flags[index] | 1);
	}
	list.child = &rows[0];
	list.focused_child = &rows[0];
	definition.child_widgets.count = count;
	definition.child_widgets.address = references;
	definition_of = &definition;
}
int main(void)
{
	unsigned long flags[WINDOW_MAXIMUM_ROWS];
	(void)flags;
'''


def program(body):
    ui = UI_WIDGET.read_text()
    functions = MENU_FUNCTIONS.read_text()
    walk = "\n".join(probe_source.function_in(ui, name, "ui_widget.c") for name in (
        "column_list_next_reference", "ui_widget_port_list_row_flags", "ui_widget_port_row_flags"))
    live = "\n".join(probe_source.function_in(functions, name, "menu_functions.c") for name in (
        "focus_child", "live_shown", "ui_widget_port_row_shown_when_hidden", "ui_widget_port_live_rows",
        "menu_row_disabled", "menu_row_disabled_description", "ui_widget_port_disabled_row_activation",
        "ui_widget_port_row_unavailable"))
    masks = "\n".join(probe_source.macro(UI_WIDGET, name) for name in (
        "UI_WIDGET_PORT_ROW_CONDITION_MASK", "UI_WIDGET_PORT_ROW_DISABLED_UNKNOWN"))
    events = "#define BUTTON_A 0\n#define EVENT_CUSTOM_ACTIVATION 1\n#define BUTTON_B 2\n"
    return PREAMBLE + events + masks + "\n" + walk + "\n" + live + "\n" + HARNESS + body + "\n\treturn 0;\n}\n"


def run(body, development=False, ios=False):
    directory = Path(tempfile.mkdtemp())
    try:
        source = directory / "conditions.c"
        source.write_text(program(("development = 1;\n" if development else "") + body))
        # (the header alone: its folder also holds the port's own stdio.h, which the probe must not take)
        shutil.copy(HEADER, directory / HEADER.name)
        cc.build([source], output=directory / "conditions", apple=True, relaxed=("unused-function", "unused-variable"),
                 sanitize=True, includes=[directory], defines=["HALO_IOS=1"] if ios else [])
        return subprocess.run([str(directory / "conditions")], capture_output=True, text=True)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def test_each_row_has_the_conditions_of_its_own_reference():
    """A reference that names no widget is not an instance, and the game's own flag bit is not a condition."""
    result = run(r'''
	unsigned long given[4] = { 0, MENU_DISABLED_INTERNET_OFF, MENU_SHOWN_KEYBOARD, MENU_DISABLED_NO_CONTROLLER };
	build(given, 4);
	/* (an unnamed reference between the second and third rows) */
	memmove(&references[3], &references[2], 2 * sizeof(references[0]));
	references[2].widget_tag.index = NONE;
	references[2].flags = MENU_DISABLED_SPLIT_NEEDS_PAD;
	definition_of->child_widgets.count = 5;
	if (ui_widget_port_list_row_flags(&list, flags, WINDOW_MAXIMUM_ROWS) != 4)
		return 1;
	if (flags[0] != 0 || flags[1] != MENU_DISABLED_INTERNET_OFF || flags[2] != MENU_SHOWN_KEYBOARD ||
		flags[3] != MENU_DISABLED_NO_CONTROLLER)
		return 2;
	if (ui_widget_port_row_flags(&rows[1]) != flags[1] || ui_widget_port_row_flags(&rows[3]) != flags[3])
		return 3;
	/* (a row of no list, and a widget that is no column list) */
	if (ui_widget_port_row_flags(NULL) != 0 || ui_widget_port_row_flags(&list) != 0 ||
		ui_widget_port_list_row_flags(&rows[0], flags, 4) != 0)
		return 4;
''')
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr[-800:])


def test_a_list_that_declares_no_condition_is_never_walked_or_held_to_anything():
    """Lists whose rows the game makes in code are not in step with their references: they stay as they were."""
    result = run(r'''
	unsigned long given[3] = { 0, 0, 0 };
	build(given, 3);
	references[1].widget_tag.index = 99;
	if (ui_widget_port_list_row_flags(&list, flags, WINDOW_MAXIMUM_ROWS) != 0)
		return 1;
	if (ui_widget_port_row_flags(&rows[0]) != 0 || menu_row_disabled(&rows[0]) || ui_widget_port_row_shown_when_hidden(&rows[0]))
		return 2;
	rows[1].visible = FALSE;
	list.focused_child = &rows[1];
	ui_widget_port_live_rows(&list);
	if (rows[1].visible || list.focused_child != &rows[1])
		return 3;
''', development=True)
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr[-800:])


def test_a_list_with_a_condition_and_out_of_step_disables_every_row_in_a_release():
    """Never "no conditions": that would let a row its condition disables be chosen."""
    result = run(r'''
	unsigned long given[3] = { 0, MENU_DISABLED_INTERNET_OFF, 0 };
	build(given, 3);
	references[2].widget_tag.index = 99;
	if (ui_widget_port_list_row_flags(&list, flags, WINDOW_MAXIMUM_ROWS) != 3)
		return 1;
	if (flags[0] != MENU_DISABLED_UNKNOWN || flags[1] != MENU_DISABLED_UNKNOWN || flags[2] != MENU_DISABLED_UNKNOWN)
		return 2;
	online_answer = 1;
	if (!menu_row_disabled(&rows[0]) || !menu_row_disabled(&rows[2]))
		return 3;
''')
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr[-800:])


def test_a_development_build_stops_on_such_a_list():
    result = run(r'''
	unsigned long given[2] = { MENU_SHOWN_KEYBOARD, 0 };
	build(given, 2);
	definition_of->child_widgets.count = 1;
	ui_widget_port_list_row_flags(&list, flags, WINDOW_MAXIMUM_ROWS);
''', development=True)
    assert result.returncode == 3 and "HALT" in result.stdout, (result.returncode, result.stdout)


def test_every_disabled_condition_follows_its_setting_or_device_and_refuses_the_press():
    """Each condition on and off: the row is disabled and drawn gray only while its own condition holds, A and the
    pointer's activation are refused wherever the handler sits above the row, and any other button passes."""
    result = run(r'''
	unsigned long given[4] = { 0, MENU_DISABLED_INTERNET_OFF, MENU_DISABLED_SPLIT_NEEDS_PAD, MENU_DISABLED_NO_CONTROLLER };
	int *answers[4] = { NULL, &online_answer, &split_needs_pad_answer, &controller_answer };
	int holds[4] = { 0, 0, 1, 0 }, row, other_row;
	static struct widget_instance screen;

	build(given, 4);
	screen.focused_child = &list;
	for (row = 1; row < 4; row++)
	{
		/* (every other condition holding must not disable this row) */
		online_answer = 0; split_needs_pad_answer = 1; controller_answer = 0;
		*answers[row] = !holds[row];
		if (menu_row_disabled(&rows[row]) || ui_widget_port_row_unavailable(&rows[row]))
			return 10 + row;
		for (other_row = 1; other_row < 4; other_row++)
		{
			if (other_row != row && !menu_row_disabled(&rows[other_row]))
				return 20 + row;
		}
		online_answer = 1; split_needs_pad_answer = 0; controller_answer = 1;
		*answers[row] = holds[row];
		if (!menu_row_disabled(&rows[row]) || menu_row_disabled(&rows[0]) ||
			!ui_widget_port_row_unavailable(&rows[row]) || ui_widget_port_row_unavailable(&rows[0]))
			return 30 + row;
		list.focused_child = &rows[row];
		if (!ui_widget_port_disabled_row_activation(&screen, BUTTON_A) ||
			!ui_widget_port_disabled_row_activation(&rows[row], EVENT_CUSTOM_ACTIVATION) ||
			ui_widget_port_disabled_row_activation(&screen, BUTTON_B))
			return 40 + row;
		list.focused_child = &rows[0];
		if (ui_widget_port_disabled_row_activation(&screen, BUTTON_A))
			return 50 + row;
	}
''')
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr[-800:])


def test_a_disabled_row_shows_its_alternate_panel_and_the_others_their_own():
    result = run(r'''
	unsigned long given[4] = { 0, MENU_DISABLED_INTERNET_OFF, 0, MENU_DISABLED_NO_CONTROLLER };
	build(given, 4);
	/* a list a patch changed: the alternate the patch names, while the condition holds */
	patched_list_answer = 1;
	online_answer = 0;
	list.focused_child = &rows[1];
	alternate_answer = 9;
	if (menu_row_disabled_description(&list, 1) != 9)
		return 1;
	online_answer = 1;
	if (menu_row_disabled_description(&list, 1) != 1)
		return 2;
	list.focused_child = &rows[0];
	online_answer = 0;
	if (menu_row_disabled_description(&list, 0) != 0)
		return 3;
	/* ... and a disabled row the patch gave no alternate keeps its own panel */
	alternate_answer = NONE;
	controller_answer = 0;
	list.focused_child = &rows[3];
	if (menu_row_disabled_description(&list, 3) != 3)
		return 4;
	/* a list the generator writes: the entries after the rows' own, one for each disabled_when row, in order */
	patched_list_answer = 0;
	list.focused_child = &rows[1];
	if (menu_row_disabled_description(&list, 1) != 4)
		return 5;
	list.focused_child = &rows[3];
	if (menu_row_disabled_description(&list, 3) != 5)
		return 6;
	controller_answer = 1;
	if (menu_row_disabled_description(&list, 3) != 3)
		return 7;
''')
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr[-800:])


def test_a_row_shown_for_a_device_follows_it_every_frame_and_the_focus_leaves_a_row_that_went():
    """The class of the hot-plug bug: nothing is read once. The same list, asked again after the device changed."""
    result = run(r'''
	unsigned long given[4] = { 0, 0, MENU_SHOWN_KEYBOARD, MENU_SHOWN_NO_CONTROLLER };
	build(given, 4);
	keyboard_answer = 0;
	controller_answer = 0;
	list.focused_child = &rows[2];
	list.parameters.list.selected_index = 2;
	ui_widget_port_live_rows(&list);
	if (!rows[0].visible || !rows[1].visible || rows[2].visible || !rows[3].visible)
		return 1;
	if (list.focused_child != &rows[1] || list.parameters.list.selected_index != 1)
		return 2;
	if (!ui_widget_port_row_shown_when_hidden(&rows[2]) || ui_widget_port_row_shown_when_hidden(&rows[3]) ||
		ui_widget_port_row_shown_when_hidden(&rows[0]))
		return 3;
	keyboard_answer = 1;
	ui_widget_port_live_rows(&list);
	if (!rows[2].visible || list.focused_child != &rows[1])
		return 4;
	controller_answer = 1;
	list.focused_child = &rows[3];
	ui_widget_port_live_rows(&list);
	if (rows[3].visible || list.focused_child != &rows[2])
		return 5;
	/* (the first row gone with the focus on it: the first row that shows takes it) */
	{
		unsigned long first[3] = { MENU_SHOWN_KEYBOARD, 0, 0 };
		build(first, 3);
		keyboard_answer = 0;
		ui_widget_port_live_rows(&list);
		if (rows[0].visible || list.focused_child != &rows[1])
			return 6;
	}
''')
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr[-800:])


def test_a_touch_row_shows_on_a_phone_or_tablet_only():
    result = run(r'''
	unsigned long given[2] = { 0, MENU_SHOWN_TOUCH };
	build(given, 2);
	touch_device = 1;
	ui_widget_port_live_rows(&list);
	if (!rows[1].visible)
		return 1;
	touch_device = 0;
	ui_widget_port_live_rows(&list);
	if (rows[1].visible)
		return 2;
''', ios=True)
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr[-800:])


if __name__ == "__main__":
    for name, test in sorted(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
    print("row conditions: ok")
