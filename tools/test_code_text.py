"""Text that code shows comes from the string catalog (tools/code_text.py): one wording, in the menu files with an ID.

The class: a line built in code that a translation cannot reach. These tests keep the route whole: the generated
header, the menu files' list and the catalog hold the same strings in the same order, no shipped source keeps a copy
of an entry's English, the header gives each English string its index (run from the real header), and the screens
that show a refusal draw the catalog's string.
"""
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import code_text
import test_hardcoded_text
import test_menu_catalog
from probekit import cc, source

INCLUDE = ROOT / 'port/linux/include'
SHARED = ROOT / 'port/assets/menus/xbox/multiplayer.shared.xml'
MENU = 'port/linux/game/menu_functions.c'
PROBE = r"""
#include <stdio.h>
#include "halo_network_join_wire.h"
int main(void) {
    int entry;
    unsigned char extension[HALO_NETWORK_MODE_OPTIONS_SIZE] = {0};
    for (entry = 0; entry < HALO_CODE_TEXT_COUNT; entry++)
        printf("%d\t%d\t%s\n", entry, halo_code_text_find(halo_code_text_english(entry)), halo_code_text_english(entry));
    printf("list\t%s\n", HALO_CODE_TEXT_LIST);
    printf("none\t%d\t%d\t%d\n", halo_code_text_find("Not the catalog's."), halo_code_text_find(NULL),
        halo_code_text_english(HALO_CODE_TEXT_COUNT) != NULL);
    /* every reason the two headers give is an entry */
    printf("reason\t%d\n", halo_code_text_find(halo_network_kind_reason(1)));
    printf("reason\t%d\n", halo_code_text_find(halo_network_kind_reason(2)));
    printf("reason\t%d\n", halo_code_text_find(halo_network_kind_reason(3)));
    printf("reason\t%d\n", halo_code_text_find(halo_network_kind_reason(0x80)));
    printf("reason\t%d\n", halo_code_text_find(halo_network_kind_reason(0x40)));
    extension[15] = 1;
    printf("reason\t%d\n", halo_code_text_find(halo_network_options_reason(extension)));
    printf("reason\t%d\n", halo_code_text_find(HALO_NETWORK_ENEMY_VEHICLE_ENTRY_LABEL));
    printf("reason\t%d\n", halo_code_text_find(HALO_NETWORK_ENEMY_VEHICLE_ENTRY_MESSAGE));
    printf("reason\t%d\n", halo_code_text_find(HALO_NETWORK_ENEMY_VEHICLE_ENTRY_MAYBE_MESSAGE));
    printf("reason\t%d\n", halo_code_text_find(halo_network_rejection_message(HALO_NETWORK_REJECTION_LINK_REQUIRED)));
    printf("reason\t%d\n", halo_code_text_find(halo_network_rejection_message(HALO_NETWORK_REJECTION_VPN_BLOCKED)));
    printf("reason\t%d\n", halo_code_text_find(halo_network_rejection_message(HALO_NETWORK_REJECTION_LINK_INVALID)));
    printf("reason\t%d\n", halo_code_text_find(halo_network_rejection_message(13)));
    printf("reason\t%d\n", halo_code_text_find(halo_network_rejection_message(7)));
    return 0;
}
"""


def headers_of(name, found=None):
    """A header of the port's include folder and the headers of that folder it includes, however deep."""
    found = set() if found is None else found
    if name not in found and (INCLUDE / name).is_file():
        found.add(name)
        for included in re.findall(r'^\s*#\s*include\s+"([^"]+)"', (INCLUDE / name).read_text(encoding='latin-1'), re.M):
            headers_of(included, found)
    return found


def shipped_list():
    for element in ET.parse(SHARED).iter('strings'):
        if element.get('name') == code_text.LIST:
            return [(string.get('text'), string.get('id')) for string in element.findall('string')]
    return []


def test_the_generated_header_is_current():
    assert code_text.HEADER.read_text(encoding='utf-8') == code_text.header(), 'run python3 tools/code_text.py --write'


def test_the_menu_files_and_the_catalog_hold_every_entry_in_order():
    shipped = shipped_list()
    assert [text for text, _ in shipped] == [text for _, text in code_text.ENTRIES], 'run python3 tools/xbox_menus.py'
    catalog = test_menu_catalog.catalog()
    for text, identifier in shipped:
        assert identifier and catalog.get(identifier) == text, f'{text!r} has no catalog ID: run tools/menu_catalog.py --write'


def test_no_shipped_source_keeps_a_copy_of_an_entrys_english():
    texts = {text for _, text in code_text.ENTRIES}
    copies = [f'{name}:{line}: {body}' for name, text in test_hardcoded_text.sources()
              for line, _, body, _ in test_hardcoded_text.literals(text) if body.replace('\\"', '"') in texts]
    assert not copies, 'use the entry\'s HALO_TEXT_ macro (halo_code_text.h):\n' + '\n'.join(copies)


def test_the_guard_looks_at_the_files_the_entries_came_from():
    """Without this the guard would pass a new literal reason in these headers."""
    assert {'port/linux/include/halo_network_content.h', 'port/linux/include/halo_network_join_wire.h'} <= \
        test_hardcoded_text.SCREEN_FILES
    assert code_text.HEADER.relative_to(ROOT).as_posix() in test_hardcoded_text.CATALOG_HEADERS


def test_the_header_finds_every_entry_and_every_reason_is_one():
    if not cc.available():
        pytest.skip('no C compiler')
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / 'probe.c'
        probe.write_text(PROBE)
        for header in headers_of('halo_network_join_wire.h'):  # alone: the port's folder shadows the system headers
            shutil.copy(INCLUDE / header, directory)
        binary = cc.build([probe], output=Path(directory) / 'probe', includes=[directory])
        lines = [line.split('\t') for line in subprocess.run([str(binary)], check=True, capture_output=True,
                                                             text=True).stdout.splitlines()]
    entries = [line for line in lines if line[0].isdigit()]
    assert [(int(entry), int(found), text) for entry, found, text in entries] == \
        [(index, index, text) for index, (_, text) in enumerate(code_text.ENTRIES)]
    assert ['list', 'pc\\' + code_text.LIST.replace('/', '\\')] in lines
    assert ['none', '-1', '-1', '0'] in lines
    reasons = [int(line[1]) for line in lines if line[0] == 'reason']
    assert len(reasons) == 14 and all(reason >= 0 for reason in reasons), reasons


def test_the_screens_that_show_a_refusal_draw_the_catalogs_string():
    """The drawing itself is run in tools/test_browser_layout_c.py (a catalog string shows, cut to its box; the English
    shows without one); here, that both screens reach it and it reads the generated list."""
    source.assert_reaches(MENU, 'browser_join_block_text', 'code_text_show')
    source.assert_reaches(MENU, 'direct_link_step', 'code_text_show')
    source.assert_reaches(MENU, 'code_text_show', 'HALO_CODE_TEXT_LIST')
    source.assert_reaches(MENU, 'code_text_show', 'halo_code_text_find')
