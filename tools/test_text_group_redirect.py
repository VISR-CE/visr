"""The disc-read path of the console-wording redirect: `unicode_string_list_get_string` (source/text/text_group.c) itself, run
against fake string lists, with the menus loaded and not. A mapped disc string reads the catalog's wording (the Xbox-look
list the menu builder named), the disc's own text stands without the catalog or for an unmapped index or list, and the
catalog's own lists are not redirected again. Mutants of the redirect must fail the probe."""
from pathlib import Path
import shutil
import subprocess
import tempfile

import pytest

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
HEADERS = ('menu_legend_strings.h', 'disc_text_redirect.h')

STAND_INS = {
    'cseries.h': '''#ifndef CSERIES_H
#define CSERIES_H
#include <stddef.h>
#include <string.h>
#include <strings.h>
#define NONE -1
#define NUMBEROF(array) (sizeof(array) / sizeof(*(array)))
typedef int boolean;
static inline long csstrcasecmp(const char *a, const char *b) { return strcasecmp(a, b); }
#endif
''',
    'tag_files/tag_groups.h': '''#ifndef TAG_GROUPS_H
#define TAG_GROUPS_H
struct tag_block { long count; void *address; void *definition; };
struct tag_data { long size; unsigned long pad; long file_offset; void *address; void *definition; };
long tag_loaded(long group_tag, const char *name);
void *tag_get(long group_tag, long tag_index);
char *tag_get_name(long tag_index);
void *tag_block_get_element_with_size(struct tag_block *block, long index, long size);
#define TAG_BLOCK_GET_ELEMENT(block_address, index, type) ((type *)tag_block_get_element_with_size((block_address), (index), sizeof(type)))
#endif
''',
    'tag_files/tag_files.h': '#ifndef TAG_FILES_H\n#define TAG_FILES_H\n#endif\n',
    'text/text_group.h': '''#ifndef TEXT_GROUP_H
#define TEXT_GROUP_H
#include "tag_files/tag_groups.h"
enum { STRING_LIST_TAG = 'str#', UNICODE_STRING_LIST_TAG = 'ustr' };
struct string_list { struct tag_block strings; };
struct string_list_entry { struct tag_data string; };
#define string_list_definition_get(index) ((struct string_list *)tag_get(STRING_LIST_TAG, (index)))
#define unicode_string_list_definition_get(index) ((struct string_list *)tag_get(UNICODE_STRING_LIST_TAG, (index)))
wchar_t *unicode_string_list_get_string(long tag_index, short string_index);
#endif
''',
    'custom_edition_maps.h': '''#ifndef CUSTOM_EDITION_MAPS_H
#define CUSTOM_EDITION_MAPS_H
#include <stddef.h>
wchar_t *custom_edition_maps_name(short display_index);
wchar_t *custom_edition_maps_description(short display_index);
#endif
''',
}

PROBE = r'''
#include <stdio.h>
#include <stdlib.h>
#include "text_group.c"

wchar_t *custom_edition_maps_name(short i) { (void)i; return NULL; }
wchar_t *custom_edition_maps_description(short i) { (void)i; return NULL; }

/* fake tags: 1 the disc's error list, 2 the catalog's, 3 an unmapped disc list, 4 the disc's game text, 5 the catalog's disc_text */
static char const *const names[] = {"", "ui\\shell\\strings\\displayed_error_messages", "pc\\xbox\\strings\\displayed_error_messages",
                                    "ui\\shell\\strings\\game_variant_descriptions", "ui\\multiplayer_game_text", "pc\\xbox\\strings\\disc_text"};
static int menus_loaded = 1;
static struct string_list lists[6];
static struct string_list_entry entries[6][40];

static void fill(int tag, int index, wchar_t const *text)
{
    size_t length = wcslen_short(text);
    wchar_t *copy = calloc(length + 1, sizeof(wchar_t));
    memcpy(copy, text, length * sizeof(wchar_t));
    entries[tag][index].string.address = copy;
    entries[tag][index].string.size = (long)((length + 1) * sizeof(wchar_t));
    if (lists[tag].strings.count <= index) lists[tag].strings.count = index + 1;
    lists[tag].strings.address = entries[tag];
}

long tag_loaded(long group, const char *name)
{
    int i;
    if (!menus_loaded || group != 'ustr') return NONE;
    for (i = 1; i < 6; i++) if (!strcmp(names[i], name)) return i;
    return NONE;
}
void *tag_get(long group, long index) { (void)group; return &lists[index]; }
char *tag_get_name(long index) { return (char *)names[index]; }
void *tag_block_get_element_with_size(struct tag_block *block, long index, long size) { return (char *)block->address + index * size; }

static int failures;
static void expect(char const *what, wchar_t *got, wchar_t const *want)
{
    if (wcscmp_short(got, want)) { printf("FAIL %s\n", what); failures++; }
}

int main(void)
{
    fill(1, 15, L"Saving... please don't\r\nturn off your Xbox\r\nconsole.");
    fill(1, 14, L"A controller\r\nmemory card error\r\nhas occurred.");
    fill(1, 16, L"Another ui.map's text at a mapped index");
    fill(2, 16, L"Creating... catalog");
    fill(1, 2, L"disc two");
    fill(2, 15, L"Saving... your Mac.");
    fill(2, 14, L"A storage error");
    fill(2, 2, L"catalog two");
    fill(3, 15, L"unmapped list");
    fill(4, 34, L"Waiting for another Xbox console");
    fill(4, 33, L"Waiting for another Xbox console");
    fill(5, 0, L"Waiting for another player");
    fill(5, 34 > 4 ? 3 : 0, L"decoy at the disc index");
    expect("mapped string reads the catalog", unicode_string_list_get_string(1, 15), L"Saving... your Mac.");
    expect("another mapped string", unicode_string_list_get_string(1, 14), L"A storage error");
    expect("catalog index differs from the disc's", unicode_string_list_get_string(4, 34), L"Waiting for another player");
    expect("unmapped index in a mapped list", unicode_string_list_get_string(1, 2), L"disc two");
    expect("mapped index in an unmapped list", unicode_string_list_get_string(3, 15), L"unmapped list");
    expect("the catalog's own list is not redirected", unicode_string_list_get_string(2, 15), L"Saving... your Mac.");
    expect("a mapped index with other text on the disc is left alone", unicode_string_list_get_string(1, 16), L"Another ui.map's text at a mapped index");
    menus_loaded = 0;
    expect("no menus: the disc's text stands", unicode_string_list_get_string(1, 15), L"Saving... please don't\r\nturn off your Xbox\r\nconsole.");
    expect("no menus: the game text stands", unicode_string_list_get_string(4, 34), L"Waiting for another Xbox console");
    return failures != 0;
}
'''
# the helpers keep the probe free of libc wide-character functions, which assume the host's wchar_t width
PRELUDE = r'''
#include <stddef.h>
static size_t wcslen_short(wchar_t const *s) { size_t n = 0; while (s[n]) n++; return n; }
static int wcscmp_short(wchar_t const *a, wchar_t const *b) { while (*a && *a == *b) { a++; b++; } return *a != *b; }
'''


def run(mutate=None):
    if not cc.available():
        pytest.skip('no C compiler')
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for name, text in STAND_INS.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)
        for header in HEADERS:
            shutil.copy(ROOT / 'port/linux/include' / header, folder)
        if mutate and len(mutate) == 3:  # a mutant of the redirect table's header
            old, new, header = mutate
            text = (folder / header).read_text()
            assert old in text, old
            (folder / header).write_text(text.replace(old, new))
            mutate = None
        source = (ROOT / 'source/text/text_group.c').read_text()
        if mutate:
            old, new = mutate
            assert old in source, old
            source = source.replace(old, new)
        (folder / 'text_group.c').write_text(source)
        (folder / 'probe.c').write_text(PRELUDE + PROBE)
        binary = cc.build([folder / 'probe.c'], output=folder / 'probe', includes=[folder],
                          options=['-fshort-wchar'], relaxed=['unused-function', 'unused-variable'])
        result = subprocess.run([str(binary)], capture_output=True, text=True)
        return result.returncode, result.stdout


def test_the_disc_read_redirects_mapped_strings_to_the_catalog():
    code, output = run()
    assert code == 0, output


@pytest.mark.parametrize('mutant', [
    ('catalog != NONE', '0'),
    ('disc_text_hash(disc_text) == disc_text_sources[i].disc_hash', '1', 'disc_text_redirect.h'),
    ('source->catalog_index', 'string_index'),
    ('disc_text_source_for(name, string_index, result)', 'disc_text_source_for(name, 0, result)'),
    ('source ? tag_loaded(', 'tag_loaded(NULL ? 0 : '),
    ('result = unicode_string_list_get_string(catalog,', 'result = (wchar_t *)L"x"; (void)unicode_string_list_get_string(catalog,'),
])
def test_mutants_of_the_redirect_fail_the_probe(mutant):
    old, new = mutant[:2]
    try:
        code, output = run(mutant)
    except cc.BuildError:
        return  # a mutant that does not build is dead too
    assert code != 0, f'the probe passed with: {old} -> {new}'


# every list the Map screen's panel reads by display index, from the generated screen: (widget, what it shows)
MAP_PANEL_LISTS = (('mp_map_right_name', 'name'), ('mp_map_right_data', 'words'))
MAP_PANEL_PROBE = r'''
#include <stdio.h>
#include "text_group.c"

wchar_t *custom_edition_maps_name(short i) { return i == 0x6000 ? (wchar_t *)L"CE name" : NULL; }
wchar_t *custom_edition_maps_description(short i) { return i == 0x6000 ? (wchar_t *)L"CE words" : NULL; }
static char const *const names[] = {"", NAME_LIST, WORDS_LIST};
static struct string_list lists[3];
long tag_loaded(long group, const char *name) { (void)group; (void)name; return NONE; }
void *tag_get(long group, long index) { (void)group; return &lists[index]; }
char *tag_get_name(long index) { return (char *)names[index]; }
void *tag_block_get_element_with_size(struct tag_block *block, long index, long size) { return (char *)block->address + index * size; }

int main(void)
{
    int failures = 0;
    if (wcscmp_short(unicode_string_list_get_string(1, 0x6000), L"CE name")) { printf("FAIL name\n"); failures++; }
    if (wcscmp_short(unicode_string_list_get_string(2, 0x6000), L"CE words")) { printf("FAIL words\n"); failures++; }
    return failures != 0;
}
'''


def test_the_map_panel_reads_a_custom_edition_map_through_every_list_it_uses():
    """Bug class: a renamed copy of a list the Custom Edition redirect knows by name. The Map screen's panel draws a
    map's name and words from string lists by its display index; a Custom Edition campaign map's difficulties showed
    "<missing string>" because the words list is map_data's player counts under a new name (tools/xbox_menus.py) that
    text_group.c's redirect did not know. The lists come from the generated screen, as the menu loader names their tags."""
    import xml.etree.ElementTree as ET

    if not cc.available():
        pytest.skip('no C compiler')
    screen = ET.parse(ROOT / 'port/assets/menus/xbox/main_menu.multiplayer_type_select.mp_map_select.xml').getroot()
    widgets = {e.get('name', '').rsplit('/', 1)[-1]: e for e in screen.iter('widget')}
    tags = {what: 'pc\\' + widgets[name].get('string_list').replace('/', '\\') for name, what in MAP_PANEL_LISTS}
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for name, text in STAND_INS.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)
        for header in HEADERS:
            shutil.copy(ROOT / 'port/linux/include' / header, folder)
        shutil.copy(ROOT / 'source/text/text_group.c', folder)
        quoted = {what: '"' + tag.replace('\\', '\\\\') + '"' for what, tag in tags.items()}
        (folder / 'probe.c').write_text(PRELUDE + f'#define NAME_LIST {quoted["name"]}\n#define WORDS_LIST {quoted["words"]}\n'
                                        + MAP_PANEL_PROBE)
        binary = cc.build([folder / 'probe.c'], output=folder / 'probe', includes=[folder],
                          options=['-fshort-wchar'], relaxed=['unused-function', 'unused-variable'])
        result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, (tags, result.stdout)
