"""Catch a dialog message its panel cannot hold: a line wider than the panel, or a line that runs into the buttons at the
panel's foot. `dialog_message_fits` refuses both when the menus are built, and every literal message in the shipped
menus passes it."""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import menu_text_metrics  # noqa: E402
import xbox_menus  # noqa: E402
from probekit import source  # noqa: E402

needs_metrics = pytest.mark.skipif(not menu_text_metrics.available(), reason="needs the menus' font metrics")


@needs_metrics
def test_a_message_that_reaches_the_legend_is_refused():
    rows = menu_text_metrics.line_height(xbox_menus.menu_geometry.BAR_FONT)
    fit = (xbox_menus.DIALOG_BUTTON[1] - xbox_menus.DIALOG_TEXT_Y) // rows
    xbox_menus.dialog_message_fits('test/question', '\\n'.join(['Short line.'] * fit))
    with pytest.raises(ValueError, match='reach the legend'):
        xbox_menus.dialog_message_fits('test/question', '\\n'.join(['Short line.'] * (fit + 1)))


@needs_metrics
def test_a_line_wider_than_the_panel_is_refused():
    xbox_menus.dialog_message_fits('test/question', 'A short line.')
    with pytest.raises(ValueError, match='wider than the dialog'):
        xbox_menus.dialog_message_fits('test/question', 'A line that goes on well past the edge of its panel.')


def test_the_menus_dialogs_fit():
    xbox_menus.send_log_confirmation(ET.Element('menus'), set())



@needs_metrics
def test_every_literal_message_in_the_shipped_menus_fits():
    """Class: a literal message placed in the alert panel that nobody measured. Every one the generated menus hold is
    measured here, whichever builder wrote it."""
    messages = {}
    for path in sorted((source.ROOT / 'port/assets/menus/xbox').glob('*.xml')):
        for element in ET.parse(path).getroot().iter('widget'):
            if element.get('bitmap', '').endswith('bitmaps/alert_bkd') and element.get('text'):
                messages[element.get('name')] = element.get('text')
    assert messages
    for name, message in messages.items():
        xbox_menus.dialog_message_fits(name, message)
