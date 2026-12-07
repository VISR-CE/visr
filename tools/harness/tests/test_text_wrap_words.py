"""The real unicode text layout (draw_string.c: parse_unicode_string, draw_unicode_string and what measures with it) and
the error dialog's layout (ui_widget.c): a text box that wraps breaks its lines at spaces, in the box it is drawn in,
in every justification. The server browser's empty-list text drew "Start your own game wit" over "h CREATE GAME." and
SELECT MAP's card "Custom Campaig" over "n": the unicode parser never said where a word ends, so the draw cut every
line at a letter, and a second wrap in ui_widget.c measured lines itself, in another width and by another test. Bug
class: text measured in one box, drawn in another. There is one wrap now, the draw's own."""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness import CHECK_FAILED, build, enum_with, function, mutated, read, run, structure  # noqa: E402
from probekit import source as probe_source  # noqa: E402

CASES = ["the-browser-hint-and-the-campaign-card", "any-width-every-justification",
         "a-draw-box-narrower-than-the-widget", "a-word-longer-than-the-box", "authored-breaks-and-double-spaces",
         "a-negative-origin-at-the-edge", "a-line-not-drawn", "a-piece-from-a-cursor", "the-dialog-falls-back-wrapping"]

DRAW = ("draw_string_set_indents", "parse_string_new", "draw_string_port_reports_clear", "draw_string_port_cut_a_word",
        "draw_string_port_line_not_drawn", "draw_string_port_glyph_ink_right", "parse_unicode_string",
        "draw_unicode_string_partial", "draw_unicode_string", "text_bounds_draw_character",
        "draw_unicode_string_compute_bounds", "draw_unicode_string_compute_bounds_from_cursor")
WIDGET = ("ui_widget_port_text_unbreak", "ui_widget_port_error_text_layout")

SMALL_FONT_MODE = ("font_index = small_font_index;\n\t\tdraw_string_set_draw_mode(font_index, NONE, justification, "
                   "UI_DRAW_TEXT_WRAP_HORIZONTALLY, color);")

# a fault in a function (its name, the text, the fault) and the case that must catch it
NEGATIVE_CONTROLS = {
    "the-parser-ends-no-word": (("parse_unicode_string", "state->result = _parsed_end_of_word;",
                                 "state->result = _parsed_character;"), "the-browser-hint-and-the-campaign-card"),
    "the-parser-ends-no-word-after-an-icon": (("parse_unicode_string", "state->result = _parsed_end_of_word;",
                                               "state->result = _parsed_character;"), "a-piece-from-a-cursor"),
    "the-games-fit-test": (("draw_unicode_string",
                            "draw_string_port_glyph_ink_right((short)(cursor.x + line_width), character) <= line_bounds.x1",
                            "character->bitmap_width + cursor.x + line_width < line_bounds.x1"),
                           "any-width-every-justification"),
    "the-origin-left-out": (("draw_string_port_glyph_ink_right", "pen_x - character->bitmap_origin_x + ", "pen_x + "),
                            "a-negative-origin-at-the-edge"),
    "a-space-wraps-a-line": (("draw_unicode_string", "else if (state.result == _parsed_end_of_word)\n\t\t\t\t\t{",
                              "else if (FALSE)\n\t\t\t\t\t{"), "any-width-every-justification"),
    "the-spaces-at-a-lines-end-in-its-width": (("draw_unicode_string", "break_line_width = word_end_line_width;",
                                                "break_line_width = (short)(line_width + 0 * word_end_line_width);"), "authored-breaks-and-double-spaces"),
    "the-cut-letter-clipped-at-the-edge": (("draw_unicode_string", "draw_string_port_word_cut = TRUE;",
                                            "segment_end_index = state.string_index; draw_string_port_word_cut = TRUE;"),
                                           "a-word-longer-than-the-box"),
    "a-word-cut-not-reported": (("draw_unicode_string", "draw_string_port_word_cut = TRUE;", ""),
                                "a-word-longer-than-the-box"),
    "a-line-left-out-not-reported": (("draw_unicode_string", "draw_string_port_line_skipped = TRUE;", ""),
                                     "a-line-not-drawn"),
    "the-dialogs-small-font-unwrapped": (("ui_widget_port_error_text_layout", SMALL_FONT_MODE,
                                          SMALL_FONT_MODE.replace("UI_DRAW_TEXT_WRAP_HORIZONTALLY", "0")),
                                         "the-dialog-falls-back-wrapping"),
    "the-dialogs-box-not-centered": (("ui_widget_port_error_text_layout", "bounds->x0 += inset;", ""),
                                     "the-dialog-falls-back-wrapping"),
    "the-dialogs-breaks-kept": (("ui_widget_port_error_text_layout", "ui_widget_port_text_unbreak(text);", ""),
                                "the-dialog-falls-back-wrapping"),
}


def generated(fault=None):
    draw = read("source/text/draw_string.c")
    widget = read("source/interface/ui_widget.c")
    config = enum_with(draw, "_text_justification_left") + "\n"
    for name in ("font_drawing_globals", "font_character", "parse_string_state"):
        config += structure(draw, name) + "\n"
    config += "static struct font_drawing_globals font_drawing_globals;\n"
    config += "static struct { rectangle2d bounds; struct font_header *last_font_header; } text_bounds_globals;\n"
    for name in ("draw_string_port_word_cut", "draw_string_port_line_skipped"):
        config += re.search(rf"^static boolean {name} = FALSE;$", draw, re.M).group(0) + "\n"
    config += re.search(r"^#define UI_DRAW_TEXT_WRAP_HORIZONTALLY .*$", widget, re.M).group(0) + "\n"
    code = ""
    for source, names in ((draw, DRAW), (widget, WIDGET)):
        for name in names:
            text = function(source, name)
            if fault and name == fault[0]:
                text = mutated(text, fault[1], fault[2])
            code += text.replace("void draw_", "static void draw_", 1) if text.startswith("void draw_") else text
            code += "\n\n"
    return (("config.inc", config), ("under_test.inc", code))


@pytest.mark.parametrize("case", CASES)
def test_case(case):
    status, output = run(build("text_wrap_words", generated()), case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control):
    fault, case = NEGATIVE_CONTROLS[control]
    status, output = run(build("text_wrap_words", generated(fault)), case)
    assert status == CHECK_FAILED, f"the layout with a fault ({control}) passed '{case}': the test cannot see it"


def test_the_second_wrap_stays_gone():
    """The wrap ui_widget.c did itself, and the text flag that asked for it, are retired: a box two lines tall wraps as
    it draws. A menu file or a generator call that still names the flag is refused, not ignored."""
    import xml.etree.ElementTree as ET

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import xbox_menus

    assert not probe_source.defined_in(read("source/interface/ui_widget.c"), "ui_widget_port_text_wrap")
    names = re.search(r"text_flag_names\[\] = \{([^}]*)\}", read("port/linux/game/menu_tags.c")).group(1)
    assert '"wrap"' not in names and '"flashing"' in names
    root = ET.Element("menus")
    ET.SubElement(root, "widget", {"name": "xbox/a_text", "type": "text", "text_flags": "no_focus_test wrap"})
    with pytest.raises(ValueError, match="retired"):
        xbox_menus.validate(root, Path("."))
