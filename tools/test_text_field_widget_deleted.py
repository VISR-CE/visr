#!/usr/bin/env python3
"""A text field being typed in is let go when its widget is deleted.

A screen can close under the field, as an invite or the host's start does. The field kept the widget's address: a widget
made later in the same memory was taken for it, and the system's text entry stayed up over the game. The field's own code
(port/linux/game/menu_functions.c) is run here, and ui_widget.c is checked to say when it deletes a widget."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from probekit import source  # noqa: E402

MENUS = "port/linux/game/menu_functions.c"
WIDGETS = "source/interface/ui_widget.c"

PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#include <assert.h>
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define TEXT_FIELD_LENGTH 256
struct key_stroke { int unused; };
struct widget_instance { char const *name; };
static int system_shown;
static unsigned long system_milliseconds(void) { return 0; }
static boolean input_get_key(struct key_stroke *key) { (void)key; return FALSE; }
static void platform_text_field(int typing, char const *title, char const *text, int masked)
{
	(void)title; (void)text; (void)masked;
	system_shown = typing;
}
@FIELD@
static int done_calls;
static void done(char const *text) { (void)text; done_calls++; }

int main(void)
{
	struct widget_instance field = { "game name" }, other = { "other" };

	text_field_begin(&field, "abc", 32, done);
	text_field_insert("de");
	assert(system_shown && !strcmp(text_field.text, "abcde"));
	/* another widget's deletion leaves the field be */
	ui_widget_port_widget_deleted(&other);
	ui_widget_port_widget_deleted(NULL);
	assert(text_field_editing(&field) && system_shown && !strcmp(text_field.text, "abcde"));
	/* its own ends it as B does: the text from before, nothing done with it */
	ui_widget_port_widget_deleted(&field);
	assert(!text_field_editing(NULL) && !text_field_editing(&field));
	assert(!system_shown && !done_calls && !strcmp(text_field.text, "abc"));
	/* and with no field being typed in, a deletion does nothing */
	system_shown = 7;
	ui_widget_port_widget_deleted(&field);
	assert(system_shown == 7);
	return 0;
}
"""


class TextFieldWidgetDeleted(unittest.TestCase):
    def test_the_field_ends_with_its_widget(self):
        text = source.text(MENUS)
        start = text.index("static struct\n{\n\tstruct widget_instance *row;\n\tchar text[TEXT_FIELD_LENGTH];")
        end = text.index("} text_field;", start)
        field = text[start:end] + "} text_field;\nstatic unsigned long text_field_shown_time;\n"
        field += "static int text_field_passes_unshown;\n"
        for name in ("text_field_editing", "text_field_title", "text_field_start", "text_field_begin", "text_field_end",
                     "ui_widget_port_widget_deleted", "text_field_insert"):
            field += source.function(MENUS, name) + "\n"
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, "field.c")
            program.write_text(PROGRAM.replace("@FIELD@", field))
            binary = Path(folder, "field")
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-o", str(binary), str(program)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_every_deleted_widget_is_told_of_first(self):
        text = source.text(WIDGETS)
        deleting = [name for name, *_ in source.definitions(text)
                    if "dispose_pointer(widget_memory_pool, widget);" in source.function_in(text, name)]
        self.assertTrue(deleting)
        for name in deleting:
            body = source.body_in(text, name)
            self.assertIn("ui_widget_port_widget_deleted(widget);", body, name)
            self.assertLess(body.index("ui_widget_port_widget_deleted(widget);"),
                            body.index("dispose_pointer(widget_memory_pool, widget);"), name)


if __name__ == "__main__":
    unittest.main()
