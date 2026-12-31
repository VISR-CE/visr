"""Text that code shows comes from port/assets/strings/code.toml (tools/player_text.py), and its English is unchanged.

The class: a line built in code that a translation cannot reach, or that changed when it moved to the catalog. The
generated header and the catalog follow code.toml; every entry still says what the code said before it moved
(tools/player_text_origin.json, a conversion such as %s standing where a {name} stands now); every name the code gives a
value is one the entry has, and the reverse; and the C functions fill, cut, measure, translate and widen it.
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import menu_catalog
import player_text
from probekit import cc, source

ORIGIN = ROOT / 'tools/player_text_origin.json'
CONVERSION = re.compile(r'%(?:(%)|[-+ #0]*(?:\d+|\*)?(?:\.(?:\d+|\*))?(?:hh|h|ll|l|z|t|j)?[diouxXeEfgGcsSpaA@])')
CODE_FOLDERS = ('source', 'port/linux', 'port/ios', 'port/macos', 'port/tvos', 'port/visionos', 'port/runtime')
CALL = re.compile(r'\b(?:host_)?player_text(?:_fill|_filled|_values|_wide)*\s*\(')
VALUE = re.compile(r'\bPLAYER_TEXT_(?:STRING|WIDE|NUMBER)\(\s*"([^"]*)"')
ENTRY = re.compile(r'\b_text_[a-z0-9_]+\b')


def written(literal):
    """What a C or Objective-C literal's source says: its escapes undone."""
    said = re.sub(rb'\\(?:x([0-9a-fA-F]{2})|(.))', lambda match: bytes([int(match.group(1), 16)]) if match.group(1)
                  else {b'n': b'\n', b'r': b'\r', b't': b'\t'}.get(match.group(2), match.group(2)), literal.encode())
    return said.decode()


def spoken(text):
    """`text` with every value it takes as one mark, whichever way the text names it."""
    return player_text.PLACEHOLDER.sub('\0', CONVERSION.sub(lambda match: '%' if match.group(1) else '\0', text))


def code_files():
    for folder in CODE_FOLDERS:
        for path in sorted((ROOT / folder).rglob('*')):
            if path.suffix in ('.c', '.h', '.m', '.mm') and not path.name.startswith('halo_player_text'):
                yield path


def test_generated_header_and_catalog_follow_code_toml():
    assert player_text.HEADER.read_text(encoding='utf-8') == player_text.header(), 'run python3 tools/player_text.py --write'
    catalog = menu_catalog.CATALOG.read_text(encoding='utf-8')
    for identifier, english in player_text.entries().items():
        assert f'{menu_catalog.toml_quote(english)}' in catalog, f'{identifier}: run python3 tools/menu_catalog.py --write'


def test_english_is_what_the_code_said():
    """A deliberate change of wording edits player_text_origin.json too, so it shows in the review."""
    origin, texts = json.loads(ORIGIN.read_text(encoding='utf-8')), player_text.entries()
    assert list(origin) and set(origin) <= set(texts), sorted(set(origin) - set(texts))
    changed = {identifier: (was, texts[identifier]) for identifier, all_were in origin.items() for was in all_were
               if spoken(written(was)) != spoken(texts[identifier])}
    assert not changed


def test_the_comparison_sees_a_changed_letter_and_a_lost_value():
    assert spoken('%s of %ld at 100%%') == spoken('{a} of {b} at 100%')
    assert spoken('%s left') != spoken('left')
    assert spoken('Couldn’t reach %@') != spoken("Couldn't reach {host}")


def calls(text):
    """(entry names, value names) of each call that shows an entry."""
    masked = source.mask(text)
    for match in CALL.finditer(masked):
        depth, end = 0, match.end() - 1
        while end < len(masked):
            depth += {'(': 1, ')': -1}.get(masked[end], 0)
            end += 1
            if not depth:
                break
        # the entries named in this call, not those of a call inside one of its values
        inner = [other for other in CALL.finditer(masked, match.end(), end)]
        own, at = '', match.end()
        for other in inner:
            if other.start() < at:
                continue
            depth, close = 0, other.end() - 1
            while close < end:
                depth += {'(': 1, ')': -1}.get(masked[close], 0)
                close += 1
                if not depth:
                    break
            own += text[at:other.start()]
            at = close
        own += text[at:end]
        yield match.group(0), ENTRY.findall(own), VALUE.findall(own)


def test_values_named_in_code_are_the_ones_the_entries_have():
    texts = player_text.entries()
    names = {player_text.constant(identifier): player_text.values(english)
             for identifier, english in texts.items()}
    wrong, used = [], set()
    for path in code_files():
        text = path.read_text(encoding='utf-8', errors='replace')
        if '_text_' not in text:
            continue
        used |= set(ENTRY.findall(source.mask(text))) & set(names)
        for call, found, values in calls(text):
            for entry in found:
                if entry in names and names[entry] != set(values) and ('fill' in call or names[entry]):
                    wrong.append(f'{path.relative_to(ROOT)}: {entry} has {sorted(names[entry])}, given {sorted(values)}')
    assert not wrong
    assert not set(names) - used, 'entries no code shows: ' + ', '.join(sorted(set(names) - used))


def test_the_value_check_reads_nested_calls():
    text = ('player_text_fill(out, size, _text_a_b, PLAYER_TEXT_STRING("x", player_text(_text_c_d)),'
            ' PLAYER_TEXT_NUMBER("n", (long)(1)));')
    assert [(entries, values) for _, entries, values in calls(text)] == [(['_text_a_b'], ['x', 'n']), (['_text_c_d'], [])]


PROBE = r"""
#include <stdio.h>
#include <string.h>
#include "halo_player_text.h"
#include "translation.h"

static void narrow(const char *label, const char *text) { printf("%s\t", label); for (; *text; text++) printf(*text == '\n' ? "\\n" : *text == '\r' ? "\\r" : "%c", *text); puts(""); }
static void wide(const char *label, const unsigned short *text) { printf("%s\t", label); while (*text) printf("%04x", *text++); puts(""); }

int main(int count, char **arguments)
{
	static const struct halo_menu_translation table[] = {
		{ "code.probe.pair", "{second} vor {first}" },
	};
	char out[64], tiny[5];
	unsigned short broad[64], small[3];
	int entry;
	size_t length;
	static const unsigned short name[] = { 'Z', 0x00e9, 0xd83d, 0xde00, 0 };

	player_text_use_language(count > 1 ? arguments[1] : NULL, table, 1);
	for (entry = 0; entry < NUMBER_OF_PLAYER_TEXTS; entry++)
	{
		narrow("n", player_text(entry));
		wide("w", player_text_wide(entry));
		printf("same\t%d\n", player_text(entry) == player_text(entry) && player_text_wide(entry) == player_text_wide(entry));
	}
	player_text_fill(out, sizeof(out), _text_probe_pair, PLAYER_TEXT_STRING("first", "{second}"), PLAYER_TEXT_NUMBER("second", -7));
	narrow("pair", out);
	player_text_fill(out, sizeof(out), _text_probe_pair, PLAYER_TEXT_WIDE("first", name), PLAYER_TEXT_STRING("second", NULL));
	narrow("widevalue", out);
	player_text_fill_wide(broad, 64, _text_probe_pair, PLAYER_TEXT_STRING("first", "\xf0\x9f\x98\x80"), PLAYER_TEXT_NUMBER("second", 1));
	wide("pairwide", broad);
	length = player_text_fill(tiny, sizeof(tiny), _text_probe_accent, PLAYER_TEXT_NUMBER("unused", 0));
	printf("cut\t%zu\t%s\n", length, tiny);
	length = player_text_fill_wide(small, 3, _text_probe_pair, PLAYER_TEXT_STRING("first", "a\xf0\x9f\x98\x80"), PLAYER_TEXT_NUMBER("second", 1));
	printf("cutwide\t%zu\t%d\n", length, small[0] == 'a' && small[1] == 0);
	printf("measure\t%zu\n", player_text_fill(NULL, 0, _text_probe_accent, PLAYER_TEXT_NUMBER("unused", 0)));
	printf("measurewide\t%zu\n", player_text_fill_wide(NULL, 0, _text_probe_accent, PLAYER_TEXT_NUMBER("unused", 0)));
	printf("outside\t%d%d\n", !*player_text(NUMBER_OF_PLAYER_TEXTS), !*player_text_wide(NUMBER_OF_PLAYER_TEXTS));
	return 0;
}
"""
PROBE_TEXTS = '[code.probe]\npair = "{first} then {second}"\naccent = "abc’def"\nlines = "One\\ntwo {left} \\"q\\""\nmenu = "One\\r\\ntwo"\n'


@pytest.fixture(scope='module')
def probe():
    if not cc.available():
        pytest.skip('no C compiler')
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        yield lambda *arguments: run(folder, arguments), folder


def run(folder, arguments):
    program = folder / 'probe'
    if not program.exists():
        (folder / 'include').mkdir()
        (folder / 'src').mkdir()
        (folder / 'include/halo_player_text_list.h').write_text(player_text.header(player_text.entries(PROBE_TEXTS)), encoding='utf-8')
        for path in ('include/halo_player_text.h', 'src/player_text.c', 'src/translation.h'):
            (folder / path).write_text((ROOT / 'port/linux' / path).read_text(encoding='utf-8'), encoding='utf-8')
        (folder / 'probe.c').write_text(PROBE, encoding='utf-8')
        cc.build([folder / 'probe.c', folder / 'src/player_text.c'], output=program, includes=[folder / 'include', folder / 'src'])
    lines = subprocess.run([str(program), *arguments], check=True, capture_output=True, text=True).stdout.splitlines()
    return [tuple(line.split('\t')) for line in lines]


def one(lines, label):
    return next(line[1:] for line in lines if line[0] == label)


def utf16(text):
    return text.encode('utf-16-be').hex()


def test_english(probe):
    lines = probe[0]()
    texts = ['{first} then {second}', 'abc’def', 'One\\ntwo {left} "q"', 'One\\r\\ntwo']
    assert [line[1] for line in lines if line[0] == 'n'] == texts
    assert [line[1] for line in lines if line[0] == 'w'] == [utf16(text.replace('\\n', '\n').replace('\\r', '\r')) for text in texts]
    assert all(line[1] == '1' for line in lines if line[0] == 'same')
    assert one(lines, 'pair') == ('{second} then -7',)  # a value is not read for names again
    assert one(lines, 'widevalue') == ('Zé😀 then ',)
    assert one(lines, 'pairwide') == (utf16('😀 then 1'),)
    assert one(lines, 'cut') == (str(len('abc’def'.encode())), 'abc')  # not half a character
    assert one(lines, 'cutwide') == (str(len('a😀 then 1'.encode('utf-16-le')) // 2), '1')
    assert one(lines, 'measure') == (str(len('abc’def'.encode())),)
    assert one(lines, 'measurewide') == ('7',)
    assert one(lines, 'outside') == ('11',)


def test_pseudo_locale_keeps_names_and_a_table_moves_them(probe):
    lines = probe[0]('en-XA')
    first = next(line[1] for line in lines if line[0] == 'n')
    assert first.startswith('[{first} ') and '{second}' in first and first.endswith(']')
    assert one(lines, 'pair')[0].count('-7') == 1
    lines = probe[0]('de')
    assert one(lines, 'pair') == ('-7 vor {second}',)
    assert [line[1] for line in lines if line[0] == 'n'][1] == 'abc’def'  # not in the table: English


@pytest.mark.parametrize('wrong', ['loose = "x"', '[code.a]\nb = "x|y"', '[code.a]\nb = "{"', '[code.a]\nb = "a??/b"',
                                   '[code.a]\nb = " "', '[code.a]\nb = "x"\nb = "y"', "[code.a]\nb = 'x'"])
def test_bad_entries_are_refused(wrong):
    with pytest.raises(ValueError):
        player_text.entries(wrong)
