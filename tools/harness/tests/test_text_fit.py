"""The fit rule of the menus' text (ui_widget.c: ui_widget_port_text_fit, over the real layout of draw_string.c and the
menus' real font metrics): a text is drawn whole, or it ends in an ellipsis after the last word that fits. SELECT MAP's
tiles drew "The Silent Cartog" and "Assault on the Cc": a tile's name was a box one line tall, which neither wrapped
nor shortened its text, and the draw cut the line at the box's edge. Bug class: text that passes its box. Every text
box and every caption the menus draw goes through the one rule; a tile's name holds two lines, the last at its foot."""

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness import CHECK_FAILED, ROOT, build, enum_with, function, mutated, read, run, structure  # noqa: E402
from probekit import source as probe_source  # noqa: E402
import menu_geometry  # noqa: E402

CASES = ["select-map-tile-captions", "any-text-any-box", "a-line-that-only-just-fits", "a-line-below-the-box"]

DRAW = ("draw_string_set_indents", "parse_string_new", "draw_string_port_reports_clear", "draw_string_port_cut_a_word",
        "draw_string_port_line_not_drawn", "draw_string_port_line_cut", "draw_string_port_glyph_ink_right",
        "parse_unicode_string", "draw_unicode_string_partial", "draw_unicode_string", "text_bounds_draw_character",
        "draw_unicode_string_compute_bounds")
WIDGET = ("ui_widget_port_text_overflows", "ui_widget_port_text_fit", "ui_widget_port_text_bottom_shift")

# the stock maps' names as the disc gives them: the campaign's levels, then the multiplayer maps
STOCK_MAP_NAMES = ("The Pillar of Autumn", "Halo", "The Truth and Reconciliation", "The Silent Cartographer",
                   "Assault on the Control Room", "343 Guilty Spark", "The Library", "Two Betrayals", "Keyes", "The Maw",
                   "Battle Creek", "Blood Gulch", "Boarding Action", "Chill Out", "Chiron TL-34", "Damnation",
                   "Danger Canyon", "Death Island", "Derelict", "Gephyrophobia", "Hang 'Em High", "Ice Fields",
                   "Infinity", "Longest", "Prisoner", "Rat Race", "Sidewinder", "Timberland", "Wizard")

# a fault in a function (its name, the text, the fault) and the case that must catch it
NEGATIVE_CONTROLS = {
    "a-cut-line-not-reported": (("draw_unicode_string", "draw_string_port_line_clipped = TRUE;", ""),
                                "a-line-that-only-just-fits"),
    "a-cut-line-by-the-advance": (("draw_unicode_string", "cursor.x + unwrapped_ink_right > line_bounds.x1",
                                   "cursor.x + unwrapped_pen >= line_bounds.x1"), "a-line-that-only-just-fits"),
    "a-line-cut-at-the-left-not-reported": (("draw_unicode_string", "cursor.x + unwrapped_ink_left < line_bounds.x0 || ",
                                             ""), "any-text-any-box"),
    "a-cut-line-fits": (("ui_widget_port_text_overflows", " || draw_string_port_line_cut()", ""), "any-text-any-box"),
    "a-line-left-out-fits": (("ui_widget_port_text_overflows", " || draw_string_port_line_not_drawn()", ""),
                             "select-map-tile-captions"),
    "a-broken-word-fits": (("ui_widget_port_text_overflows", "draw_string_port_cut_a_word() || ", ""),
                           "select-map-tile-captions"),
    "letters-where-words-fit": (("ui_widget_port_text_fit", "for (end = length; ; )", "for (end = 0; ; )"),
                                "select-map-tile-captions"),
    "no-letters-of-a-wide-word": (("ui_widget_port_text_fit", "for (end = first_word - 1; end > 0; end--)",
                                   "for (end = 0; end > 0; end--)"), "select-map-tile-captions"),
    "the-last-line-not-at-the-foot": (("ui_widget_port_text_bottom_shift", "(held - taken) * line_height", "0"),
                                      "select-map-tile-captions"),
    "a-line-left-out-not-said": (("ui_widget_port_text_fit", "*line_left_out = draw_string_port_line_not_drawn();", ""),
                                 "a-line-below-the-box"),
}


def font_tables():
    """The menus' fonts as C tables: the large one, then the small (tools/menu_font_metrics.json)."""
    fonts = json.loads((ROOT / "tools/menu_font_metrics.json").read_text())
    lines, glyphs = [], []
    for name in ("ui\\large_ui", "ui\\small_ui"):
        font = fonts[name]
        lines.append("{ %d, %d, %d, %d }" % (font["ascending_height"], font["descending_height"],
                                             font["leading_height"], font["leading_width"]))
        rows = [font["characters"].get(str(code), [0, 0, 0]) for code in range(256)]
        glyphs.append("{ " + ", ".join("{ %d, %d, %d }" % tuple(row) for row in rows) + " }")
    return "{ %s }" % ", ".join(lines), "{ %s }" % ", ".join(glyphs)


def generated(fault=None):
    draw = read("source/text/draw_string.c")
    widget = read("source/interface/ui_widget.c")
    lines, glyphs = font_tables()
    config = enum_with(draw, "_text_justification_left") + "\n"
    for name in ("font_drawing_globals", "font_character", "parse_string_state"):
        config += structure(draw, name) + "\n"
    config += "static struct font_drawing_globals font_drawing_globals;\n"
    config += "static struct { rectangle2d bounds; struct font_header *last_font_header; } text_bounds_globals;\n"
    config += "static boolean draw_string_port_word_cut, draw_string_port_line_skipped, draw_string_port_line_clipped;\n"
    for name in ("UI_DRAW_TEXT_WRAP_HORIZONTALLY", "UI_TEXT_FIT_CAPACITY", "UI_TEXT_FIT_SPACE"):
        config += probe_source.macro_in(widget, name) + "\n"
    config += f"#define FONT_LINES {lines}\n#define FONT_GLYPHS {glyphs}\n"
    config += f"#define TILE_NAME_WIDTH {menu_geometry.MAP_GRID_TILE_WIDTH - 10}\n"
    config += f"#define TILE_NAME_HEIGHT {menu_geometry.MAP_GRID_NAME_HEIGHT}\n"
    config += "#define STOCK_MAP_NAMES " + ", ".join('L"%s"' % name for name in STOCK_MAP_NAMES) + "\n"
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
    status, output = run(build("text_fit", generated()), case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control):
    fault, case = NEGATIVE_CONTROLS[control]
    status, output = run(build("text_fit", generated(fault)), case)
    assert status == CHECK_FAILED, f"the fit with a fault ({control}) passed '{case}': the test cannot see it"


def test_every_menu_text_is_drawn_by_the_fit_rule():
    """Bug class: a caption drawn by a path of its own, past the rule. A text box draws what the fit gives it, the
    captions drawn outside a text box go through `ui_widget_port_draw_text_fitted`, and the direct draws left in
    ui_widget.c are the named ones, each with its reason. A new direct draw of menu text fails here."""
    widget = read("source/interface/ui_widget.c")
    box = function(widget, "widget_instance_render_text_box")
    DRAW = r"\brasterizer_draw_unicode_string\("
    fit = re.search(r"\bdisplay_text = ui_widget_port_text_fit\(&bounds, display_text, fitted_text,", box)
    draws = [match.start() for match in re.finditer(DRAW + r"&bounds, &clip, NULL, 0, display_text\);", box)]
    assert fit and len(draws) == len(re.findall(DRAW, box)) == 1 and fit.start() < draws[0]
    # (text with icons is drawn in pieces from a cursor, and text being typed scrolls in its field)
    assert len(re.findall(r"\bdraw_string_and_hack_in_icons\(", box)) == 1
    direct = {
        "widget_instance_render_text_box": 1,   # the text the fit gave
        "ui_widget_port_draw_text_fitted": 1,   # the same, for a caption outside a text box
        "render_state_text": 1,                 # a piece of a text with icons, from a cursor
        "ui_dropdown_draw": 1,                  # a dropdown's option: the popup is as wide as its widest option
    }
    masked = probe_source.mask(widget, strings=False)
    assert len(re.findall(DRAW, masked)) == sum(direct.values()), \
        "ui_widget.c draws text directly somewhere new: draw a caption with ui_widget_port_draw_text_fitted"
    for name, count in direct.items():
        assert len(re.findall(DRAW, probe_source.mask(function(widget, name), strings=False))) == count, name


def test_the_tile_name_holds_two_lines_at_the_tiles_foot():
    """SELECT MAP's tile name is two lines of its font, flagged "bottom", inside its tile and over the tile's shade."""
    fonts = json.loads((ROOT / "tools/menu_font_metrics.json").read_text())
    line = {name: font["ascending_height"] + font["descending_height"] + font["leading_height"]
            for name, font in fonts.items()}
    g = menu_geometry
    root = ET.parse(ROOT / "port/assets/menus/xbox/main_menu.multiplayer_type_select.mp_map_select.xml").getroot()
    widgets = {element.get("name").rsplit("/", 1)[-1]: element for element in root.iter("widget")}
    name = widgets["map_grid_name"]
    assert name.get("font") == "ui\\small_ui" and "bottom" in name.get("text_flags").split()
    assert int(name.get("height")) == g.MAP_GRID_NAME_LINES * line["ui\\small_ui"] == g.MAP_GRID_NAME_HEIGHT
    places = {child.get("widget").rsplit("/", 1)[-1]: child for child in widgets["map_grid_tile_0"].iter("child")}
    x, y = int(places["map_grid_name"].get("x")), int(places["map_grid_name"].get("y"))
    assert 0 <= x and x + int(name.get("width")) <= g.MAP_GRID_TILE_WIDTH
    assert int(places["map_grid_shade"].get("y")) <= y and y + int(name.get("height")) <= g.MAP_GRID_TILE_HEIGHT
    # the flag is the menus' own, past the map's four text flags, where ui_widget.c reads it
    names = re.findall(r'"(\w+)"', probe_source.block_in(read("port/linux/game/menu_tags.c"), "text_flag_names[] ="))
    assert names.index("bottom") == 4
    assert re.search(r"\b_text_box_port_bottom_bit = (\d+)", read("source/interface/ui_widget.c")).group(1) == "4"
