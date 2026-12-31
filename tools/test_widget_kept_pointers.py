"""Bug class: a pointer kept to a deleted widget, whose address the pool gives to the next screen's widgets. Every such
pointer in ui_widget.c and menu_functions.c is found in the source, set to a widget in a probe, and must be let go of,
with what was kept beside it, by the lists the engine's delete walks (port/linux/include/ui_widget_kept.h)."""
import re
import subprocess

import pytest
from probekit import cc
from probekit import source as probe_source

WIDGET = "source/interface/ui_widget.c"
MENU = "port/linux/game/menu_functions.c"
KEPT = "port/linux/include/ui_widget_kept.h"
# only compared with the current screen's address, never read through
COMPARED_ONLY = {"last_screen"}
_POINTER = re.compile(r"^(?:static\s+)?struct\s+widget_instance\s*\*\s*(\w+)\s*(\[[^\]]*\])?\s*(?:=[^;]*)?;", re.MULTILINE)

PRELUDE = r'''
#pragma GCC diagnostic ignored "-Wunused-function"  /* the control below drops a list's only use of a let_go */
#include <assert.h>
#include <stddef.h>
#include <string.h>
#include <wchar.h>
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NUMBEROF(a) (sizeof(a) / sizeof((a)[0]))
struct widget_instance { int x; };
static struct widget_instance deleted, other;
'''


def lone_pointers(path):
    """(name, is an array) of each file-scope pointer to a widget."""
    text = probe_source.mask(probe_source.read(path))
    return [(match[1], bool(match[2])) for match in _POINTER.finditer(text) if match[1] not in COMPARED_ONLY]


def kept_in_structures():
    text = probe_source.read(MENU)
    return [(name, member, bool(dimensions)) for name, dimensions, _, body in probe_source.static_variables_in(text)
            for member in probe_source.members_in(body, "struct widget_instance")]


def run(tmp_path, program):
    if not cc.available():
        pytest.skip("a C compiler is required")
    source, binary = tmp_path / "kept.c", tmp_path / "kept"
    source.write_text(program)
    cc.build([source], output=binary, sanitize=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


def lets_go(places):
    """Each place holds the deleted widget, then another one: the first goes, the second stays."""
    lines = []
    for place in places:
        lines.append(f"\t{place} = &deleted; FORGET(NULL); assert({place} == &deleted);")
        lines.append(f"\tFORGET(&deleted); assert(!{place});")
        lines.append(f"\t{place} = &other; FORGET(&deleted); assert({place} == &other); FORGET(&other);")
    return "\n".join(lines)


def widget_program():
    any_delete = probe_source.function(WIDGET, "ui_mouse_forget_targets")
    pointers = [(name, array) for name, array in lone_pointers(WIDGET)
                if not re.search(rf"\b{name} = NULL;", any_delete)]
    assert {"ui_widget_port_build_label", "ui_widget_port_error_text_box", "ui_hold_widget", "ui_touch_legend_pressed",
            "ui_touch_legend_caption_shift_widgets"} <= {name for name, _ in pointers}
    declared = "\n".join(f"static struct widget_instance *{name}{'[UI_TOUCH_LEGEND_CAPTION_SHIFTS]' if array else ''};"
                         for name, array in pointers)
    places = [f"{name}[{index}]" for name, array in pointers if array for index in (0, 15)]
    places += [name for name, array in pointers if not array]
    functions = ["ui_touch_legend_caption_shift", "ui_touch_legend_forget_caption_shift",
                 "ui_touch_legend_note_caption_shift", "ui_widget_port_error_let_go", "ui_widget_forget_kept"]
    return PRELUDE + probe_source.read(KEPT) + probe_source.macro(WIDGET, "UI_TOUCH_LEGEND_CAPTION_SHIFTS") + "\n" + \
        declared + r'''
static short ui_touch_legend_caption_shifts[UI_TOUCH_LEGEND_CAPTION_SHIFTS];
static wchar_t const *ui_widget_port_error_text;
static int menu_told;
static void ui_widget_port_widget_deleted(struct widget_instance *widget) { menu_told += widget == &deleted; }
''' + "\n".join(probe_source.function(WIDGET, name) for name in functions) + r'''
#define FORGET ui_widget_forget_kept
int main(void)
{
	static struct widget_instance many[UI_TOUCH_LEGEND_CAPTION_SHIFTS + 1];
	int i;
''' + lets_go(places) + r'''
	assert(menu_told > 0);

	/* the error's text goes with its box, and only with it */
	ui_widget_port_error_text_box = &deleted; ui_widget_port_error_text = L"an error";
	ui_widget_forget_kept(&other); assert(ui_widget_port_error_text);
	ui_widget_forget_kept(&deleted); assert(!ui_widget_port_error_text);

	/* the next widget at a deleted caption's address is drawn where it is; the other captions keep their shifts */
	ui_touch_legend_note_caption_shift(&deleted, 5);
	ui_touch_legend_note_caption_shift(&other, 7);
	ui_touch_legend_note_caption_shift(&other, 9);
	ui_widget_forget_kept(&deleted);
	assert(ui_touch_legend_caption_shift(&deleted) == 0 && ui_touch_legend_caption_shift(&other) == 9);
	assert(ui_touch_legend_caption_shift(NULL) == 0);
	ui_widget_forget_kept(&other); assert(ui_touch_legend_caption_shift(&other) == 0);

	/* more captions than places: the newest one always has its shift */
	for (i = 0; i <= UI_TOUCH_LEGEND_CAPTION_SHIFTS; i++)
	{
		ui_touch_legend_note_caption_shift(&many[i], (short)(i + 1));
		assert(ui_touch_legend_caption_shift(&many[i]) == i + 1);
	}
	return 0;
}
'''


def menu_program():
    assert not lone_pointers(MENU), "a lone kept pointer: add it to this probe"
    kept = kept_in_structures()
    assert {("text_field", "row"), ("map_list", "grid_list"), ("chip_bindings", "row")} <= {k[:2] for k in kept}
    declared = "\n".join(f"static struct {{ int before; struct widget_instance *{member}; int beside; }} "
                         f"{name}{'[2]' if array else ''};" for name, member, array in kept)
    places = [f"{name}{index}.{member}" for name, member, array in kept for index in (("[0]", "[1]") if array else ("",))]
    functions = ["chip_binding_let_go", "text_field_let_go", "ui_widget_port_widget_deleted"]
    return PRELUDE + probe_source.read(KEPT) + declared + r'''
static int ended;
static void text_field_end(boolean keep) { assert(!keep); ended++; }
''' + "\n".join(probe_source.function(MENU, name) for name in functions) + r'''
#define FORGET ui_widget_port_widget_deleted
int main(void)
{
''' + lets_go(places) + r'''
	/* a field's text entry ends with its row, and only with it */
	ended = 0; text_field.row = &deleted;
	FORGET(&other); assert(!ended);
	FORGET(&deleted); assert(ended == 1);
	/* a chip row's whole binding goes, and only its own */
	chip_bindings[0].row = &other; chip_bindings[0].beside = 1;
	chip_bindings[1].row = &deleted; chip_bindings[1].beside = 2;
	FORGET(&deleted);
	assert(!chip_bindings[1].beside && chip_bindings[0].row == &other && chip_bindings[0].beside == 1);
	return 0;
}
'''


PROGRAMS = {"ui_widget.c": widget_program, "menu_functions.c": menu_program}


@pytest.mark.parametrize("name", PROGRAMS)
def test_every_kept_pointer_is_let_go_with_its_widget(tmp_path, name):
    result = run(tmp_path, PROGRAMS[name]())
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", PROGRAMS)
def test_a_pointer_missing_from_its_list_is_caught(tmp_path, name):
    program = PROGRAMS[name]()
    entries = re.findall(r"^\t\tUI_WIDGET_KEPT(?:_IN)?\(.*\),\n", program, re.MULTILINE)
    assert len(entries) >= 3
    for number, entry in enumerate(entries):
        folder = tmp_path / str(number)
        folder.mkdir()
        assert "ssertion" in run(folder, program.replace(entry, "")).stderr, entry


def test_a_delete_walks_the_lists():
    probe_source.assert_reaches(WIDGET, "ui_widget_delete", "ui_widget_forget_kept(widget)", depth=0)
    probe_source.assert_reaches(WIDGET, "ui_widget_delete", "ui_mouse_forget_targets(", depth=0)
