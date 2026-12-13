"""A legend caption the bar does not draw still has its text, because the press-and-hold popup reads its label from it.

The bug class: state filled only as a side effect of drawing, read by code that runs whether or not the widget is
drawn. A text box gets its text from its string list only when it is resolved, and that used to happen only inside
widget_instance_render_text_box. On touch the bar never draws a scope="select" caption such as DELETE
(ui_legend_caption_suppressed), so its text stayed empty, ui_secondary_action_note saw no secondary action, and a
hold on a custom game type opened nothing. ui_text_box_text_resolve now fills the text, and both the drawn path and
the suppressed path call it.
"""
from pathlib import Path
import re
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
UI_WIDGET = ROOT / "source/interface/ui_widget.c"


def test_string_list_text_is_resolved_in_one_place():
    """Only ui_text_box_text_resolve fills a text box's text in ui_widget.c, so no draw-only path can own it."""
    masked = source.mask(source.read(UI_WIDGET))
    assert len(re.findall(r"parameters\.text_box\.text\s*=[^=]", masked)) == len(
        re.findall(r"parameters\.text_box\.text\s*=[^=]", source.mask(source.body(UI_WIDGET, "ui_text_box_text_resolve"))))
    assert "ui_text_box_text_resolve" in source.called_names(source.body(UI_WIDGET, "widget_instance_render_text_box"))


def test_suppressed_caption_still_resolves_its_text():
    """The render switch resolves a suppressed caption's text before it skips the draw."""
    render = source.mask(source.body(UI_WIDGET, "widget_instance_render_recursive"))
    suppressed = source.block_in(render, "if (ui_legend_caption_suppressed(widget, offset))",
        "widget_instance_render_recursive")
    names = source.called_names(suppressed)
    assert "ui_text_box_text_resolve" in names, names
    assert suppressed.index("ui_text_box_text_resolve") < suppressed.index("break")


def test_the_popup_label_comes_from_the_caption_text():
    """ui_secondary_action_note reads the caption's text, which is why the suppressed path must fill it."""
    note = source.mask(source.body(UI_WIDGET, "ui_secondary_action_note"), strings=False)
    assert "parameters.text_box.text" in note
