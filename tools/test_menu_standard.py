"""The menus' standard elements: one geometry source, tall option rows, wrapped text, buttons and touch strings."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import menu_geometry  # noqa: E402


def test_geometry_header_is_generated_from_the_geometry_module():
    assert menu_geometry.HEADER.read_text(encoding='utf-8') == menu_geometry.header()


def test_generator_and_engine_take_their_shared_numbers_from_the_geometry_module():
    import xbox_menus
    for name in ('FIRST_ROW', 'ROW_HEIGHT', 'COMFORTABLE_PITCH', 'LEGEND_Y', 'DROPDOWN_PITCH'):
        assert getattr(xbox_menus, name) == getattr(menu_geometry, name), name


def test_font_metrics_table_is_checked_in_and_in_its_written_form():
    import json
    import menu_text_metrics as metrics

    assert metrics.available(), 'tools/menu_font_metrics.json is missing'
    table = json.loads(metrics.TABLE.read_text(encoding='utf-8'))
    assert list(table) == list(metrics.FONTS)
    # the file is exactly what --update writes, so --check against a map compares like with like
    assert metrics.TABLE.read_text(encoding='utf-8') == metrics.dump(table)
    for font in table.values():
        assert all(len(widths) == 3 and all(isinstance(value, int) for value in widths)
                   for widths in font['characters'].values())
    # numbers only: line metrics and per-character widths
    assert set(next(iter(table.values()))) == {'ascending_height', 'descending_height', 'leading_height',
                                               'leading_width', 'characters'}


def icon_names():
    """The button icons a string names after a '%' (ui_widget.c's icon_names, read as get_icon_type reads them)."""
    import re
    source = (ROOT / 'source/interface/ui_widget.c').read_text(encoding='latin-1')
    table = source[source.index('icon_names[NUMBER_OF_ICON_TYPES]'):].split('};')[0]
    return re.findall(r'L"([^"]+)"', table)


def icon_run_ons(text, names):
    """The places a string has an icon directly followed by a letter. A string with icons is drawn in pieces, and the
    piece after an icon is laid out alone: when it starts with a word, a wrapping box has no break before that word
    (draw_unicode_string breaks a line only after a space), so the word could be cut at a letter."""
    import re
    return [match.group(0) for name in names
            for match in re.finditer('%' + re.escape(name) + '[A-Za-z]', text, re.IGNORECASE)
            # (a longer icon's name that starts with this one is that icon: %back-button is not %back)
            if not any(other != name and text[match.start() + 1:].lower().startswith(other) for other in names)]


def test_no_menu_string_runs_a_word_into_an_icon():
    names = icon_names()
    assert 'a-button' in names and 'back' in names and len(names) >= 30
    # the check sees the fault it is for, and not the icons a space or a mark follows
    assert icon_run_ons('Press %a-buttonto join', names) == ['%a-buttont']
    assert icon_run_ons('Press %a-button to join, %back-button, or %back.', names) == []
    files = sorted((ROOT / 'port/assets/menus').rglob('*.xml')) + sorted((ROOT / 'port/assets/menus').glob('*.json'))
    files += [ROOT / 'port/linux/game/menu_functions.c', ROOT / 'port/linux/game/menu_tags.c',
              ROOT / 'source/interface/ui_widget.c']
    assert len(files) > 20
    found = {str(path.relative_to(ROOT)): icon_run_ons(path.read_text(encoding='latin-1'), names) for path in files}
    assert not {path: hits for path, hits in found.items() if hits}
