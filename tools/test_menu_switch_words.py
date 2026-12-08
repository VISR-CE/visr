"""A switch VISR draws reads ON or OFF (decision S1), never YES or NO.

A switch is a list of exactly two words that are YES and NO in either order; a longer list that holds a NO (the radar's
ALL, FRIENDS, NO) is a choice, not a switch. The words are written once, in `port_settings.SWITCH_WORDS`; the menu XML
(spinner `strings=` and the `<strings>` lists rows read through `string_list`) and the English catalog carry them."""
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import port_settings  # noqa: E402

XBOX = ROOT / 'port/assets/menus/xbox'
STRINGS = ROOT / 'port/assets/strings/en.toml'


def is_switch(words):
    return sorted(words) == ['NO', 'YES']


def yes_no_in_xml(root):
    """The name of every spinner or `<strings>` list in the XML tree that is a YES/NO switch."""
    found = [w.get('name') for w in root.iter('widget') if is_switch((w.get('strings') or '').split('|'))]
    for strings in root.iter('strings'):
        if is_switch([s.get('text') for s in strings.findall('string')]):
            found.append(strings.get('name'))
    return found


def yes_no_in_catalog(text):
    """The table of every English catalog entry list that is a YES/NO switch."""
    tables, table = {}, None
    for line in text.splitlines():
        header = re.match(r'\[(.+)\]$', line)
        if header:
            table = tables.setdefault(header.group(1), [])
        elif table is not None and '=' in line:
            table.append(line.split('=', 1)[1].strip().strip('"'))
    return [name for name, words in tables.items() if is_switch(words)]


def test_switch_words_are_on_off():
    assert port_settings.SWITCH_WORDS == ['ON', 'OFF']
    assert [word for word, _ in port_settings.ON_OFF] == port_settings.SWITCH_WORDS


def test_menus_have_no_yes_no_switch():
    for path in sorted(XBOX.glob('*.xml')):
        assert not yes_no_in_xml(ET.parse(path).getroot()), path.name


def test_catalog_has_no_yes_no_switch():
    assert not yes_no_in_catalog(STRINGS.read_text(encoding='utf-8'))


def test_team_play_switches_read_on_off():
    root = ET.parse(XBOX / 'main_menu.multiplayer_type_select.game_options_edit.xml').getroot()
    spinners = [w for w in root.iter('widget') if w.get('name', '').endswith('team_play_spinner')]
    assert len(spinners) == 2
    assert all(w.get('strings') == '|'.join(port_settings.SWITCH_WORDS) for w in spinners)


def test_radar_choice_is_not_a_switch():
    assert not is_switch(['ALL', 'FRIENDS', 'NO'])


def test_class_check_catches_an_injected_yes_no_list():
    spinner = ET.fromstring('<menus><widget name="a/b_spinner" type="spinner" strings="YES|NO"/></menus>')
    reversed_spinner = ET.fromstring('<menus><widget name="a/c_spinner" type="spinner" strings="NO|YES"/></menus>')
    string_list = ET.fromstring('<menus><strings name="a/var_x"><string text="YES"/><string text="NO"/></strings></menus>')
    assert yes_no_in_xml(spinner) == ['a/b_spinner']
    assert yes_no_in_xml(reversed_spinner) == ['a/c_spinner']
    assert yes_no_in_xml(string_list) == ['a/var_x']
    assert yes_no_in_catalog('[xbox.x]\nyes = "YES"\nno = "NO"\n') == ['xbox.x']
    assert not yes_no_in_xml(ET.fromstring('<menus><widget name="a" strings="ON|OFF"/></menus>'))
