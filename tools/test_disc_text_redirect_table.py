"""Class test: no player-visible text calls the hardware an Xbox console.

The disc's string lists name an Xbox console in many places. port/linux/include/
disc_text_redirect.h maps each of them to the string catalog's wording (built from
tools/menu_sources/strings.xml and tools/xbox_menus.py into the Xbox-look XML). These checks keep that table complete (against the disc's lists, as
recorded by key in tools/fixtures/disc_xbox_string_keys.json, and against the
maps themselves when HALO_MAPS names a folder of them), keep every message inside
its dialog for the dialog, and keep our own text clear of the wording. A probe
compiled from the header itself dumps the table, so no test parses it.
Pass a disc ui.map with `--update-fixture` to refresh the keys:

    python3 tools/test_disc_text_redirect_table.py --update-fixture /path/to/ui.map
"""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import menu_text_metrics
from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = ROOT / 'port/linux/include'
FIXTURE = ROOT / 'tools/fixtures/disc_xbox_string_keys.json'
# A string that says Xbox but names the controller, the edition or the platform's own terms is fine.
CONSOLE_WORDING = re.compile(r'xbox\s+(console|system\s+link|video\s+game)|your\s+xbox\b|an?\s+xbox\s+console|xbox\s+live|'
                             r'memory\s+card|problem\s+with\s+the\s+disc|on\s+one\s+TV', re.I)
# our own text may say a game plays on one TV (the README does); only the console's wording is out
SHIPPED_WORDING = re.compile(CONSOLE_WORDING.pattern.replace('|on\\s+one\\s+TV', ''), re.I)
PROBE = r"""
#include <stdio.h>
#include "disc_text_redirect.h"
int main(void) {
    for (size_t i = 0; i < sizeof(disc_text_sources) / sizeof(disc_text_sources[0]); i++)
        printf("%s\t%d\t%lu\t%s\t%d\n", disc_text_sources[i].disc_tag, disc_text_sources[i].disc_index, disc_text_sources[i].disc_hash,
               disc_text_sources[i].catalog_tag, disc_text_sources[i].catalog_index);
    return 0;
}
"""


@pytest.fixture(scope='module')
def sources():
    """[(disc tag, disc index, catalog list, catalog index)] from the header's own table."""
    if not cc.available():
        pytest.skip('no C compiler')
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / 'probe.c'
        source.write_text(PROBE)
        for header in ('disc_text_redirect.h',):  # alone: the port's folder shadows the system headers
            shutil.copy(INCLUDE / header, directory)
        binary = cc.build([source], output=Path(directory) / 'probe', includes=[directory])
        lines = subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout.splitlines()
    rows = []
    for line in lines:
        tag, index, disc_hash, catalog, catalog_index = line.split('\t')
        assert catalog.startswith('pc\\'), 'the catalog tag is named as menu_tags.c names its tags (pc\\...)'
        rows.append((tag, int(index), catalog[3:].replace('\\', '/'), int(catalog_index), int(disc_hash)))
    return rows


def catalog_lists():
    """The Xbox-look string lists as shipped: {list name: [text, ...]}, with \\n for a line break."""
    lists = {}
    for path in sorted((ROOT / 'port/assets/menus/xbox').glob('*.xml')):
        for element in ET.parse(path).iter('strings'):
            lists[element.get('name')] = [(s.get('text') or '').replace('\\n', '\n') for s in element.findall('string')]
    return lists


def test_table_covers_every_disc_string_that_names_a_console(sources):
    fixture = {(entry['tag'], entry['index']) for entry in json.loads(FIXTURE.read_text())}
    assert fixture, 'the fixture lists the disc strings that name a console'
    assert {(tag, index) for tag, index, _, _, _ in sources} == fixture


def test_every_row_expects_the_disc_text_the_fixture_recorded(sources):
    # the redirect replaces a string only where the disc's own text hashes to this (another ui.map is left alone)
    recorded = {(e['tag'], e['index']): e['hash'] for e in json.loads(FIXTURE.read_text())}
    assert {(tag, index): disc_hash for tag, index, _, _, disc_hash in sources} == recorded


def test_every_source_is_a_catalog_string_that_names_no_console(sources):
    lists = catalog_lists()
    for tag, index, catalog, catalog_index, _ in sources:
        assert catalog in lists, (tag, index, catalog)
        assert catalog_index < len(lists[catalog]), (tag, index)
        text = lists[catalog][catalog_index]
        assert text.strip(), (tag, index, text)
        assert not CONSOLE_WORDING.search(text.replace('\n', ' ')) and 'xbox' not in text.lower(), (tag, index, text)
        assert not re.search(r'\bconsoles?\b|DASHBOARD|blocks|\bTV\b', text, re.I), (tag, index, text)


def test_the_notices_name_the_app_not_the_hardware(sources):
    errors = catalog_lists()['xbox/strings/displayed_error_messages']
    # saving, creating a profile, creating game settings, saving a checkpoint: the risk on a phone or iPad is leaving the app
    for index in (15, 16, 17, 30):
        assert "please don't close VISR" in errors[index].replace('\n', ' '), index
    assert errors[8].startswith('VISR has gone out of sync')
    assert errors[27].rstrip().endswith('in VISR.')
    # the rows written for the disc's direct reads say what the disc's rows mean
    disc = catalog_lists()['xbox/strings/disc_text']
    assert 'another player' in disc[0] and 'one screen' in disc[1] and 'devices' in disc[2]


@pytest.mark.skipif(not menu_text_metrics.available(), reason='the disc font metrics are not available')
def test_every_redirected_error_message_fits_its_dialog(sources):
    # the error dialog's text box is 239 by 159, text at (9, 36)
    errors = catalog_lists()['xbox/strings/displayed_error_messages']
    rows = [catalog_index for _, _, catalog, catalog_index, _ in sources if catalog == 'xbox/strings/displayed_error_messages']
    assert rows
    for index in rows:
        assert menu_text_metrics.box_fits('ui\\large_ui', errors[index].replace('\n', '\r\n'), 239, 159, 9, 36), index


def test_the_disc_maps_hold_no_other_console_text(sources):
    # with HALO_MAPS (a folder of the game's maps) every string list of every map is read
    folder = os.environ.get('HALO_MAPS')
    if not folder:
        pytest.skip('set HALO_MAPS to a folder of the game maps')
    sys.path.insert(0, str(ROOT / 'tools'))
    import ui_map_tags
    covered = {(tag, index) for tag, index, _, _, _ in sources}
    for path in sorted(Path(folder).glob('*.map')):
        try:
            lists = ui_map_tags.MapReader(path.read_bytes()).string_lists()
        except Exception:
            continue
        for tag, strings in lists.items():
            for index, text in enumerate(strings):
                if CONSOLE_WORDING.search(text.replace('\r\n', ' ')):
                    assert (tag, index) in covered, (path.name, tag, index)


def test_shipped_text_never_calls_the_players_device_an_xbox_console():
    paths = [ROOT / 'port/assets/strings/en.toml', *sorted((ROOT / 'port/assets/menus').rglob('*.xml')),
             ROOT / 'tools/menu_sources/strings.xml',
             *sorted((ROOT / 'port/ios/host').glob('*.m')), *sorted((ROOT / 'port/macos').glob('*.m')),
             ROOT / 'README.md', *sorted((ROOT / 'docs/site').rglob('*.html'))]
    for path in paths:
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            if path.suffix in ('.m',) and re.match(r'\s*(//|/\*|\*)', line):
                continue
            assert not SHIPPED_WORDING.search(line), f'{path.relative_to(ROOT)}:{number}: {line.strip()[:100]}'


def text_hash(text):
    """disc_text_hash (port/linux/include/disc_text_redirect.h): FNV-1a over the characters."""
    value = 2166136261
    for character in text:
        value = ((value ^ ord(character)) * 16777619) & 0xffffffff
    return value


def update_fixture(map_path):
    sys.path.insert(0, str(ROOT / 'tools'))
    import ui_map_tags
    lists = ui_map_tags.MapReader(Path(map_path).read_bytes()).string_lists()
    entries = [{'tag': tag, 'index': index, 'hash': text_hash(text)} for tag, strings in sorted(lists.items())
               for index, text in enumerate(strings) if CONSOLE_WORDING.search(text.replace('\r\n', ' '))]
    FIXTURE.write_text(json.dumps(entries, indent=1) + '\n')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--update-fixture':
        update_fixture(sys.argv[2])
    else:
        sys.exit('usage: test_disc_text_redirect_table.py --update-fixture /path/to/ui.map')
