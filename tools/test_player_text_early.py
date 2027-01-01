#!/usr/bin/env python3
"""The words shown before the string catalog's language is chosen, or while the game is failing, and the room the
moved words have.

`player_text_use_language` runs once, well into the start. A refused folder, a failed Metal device or a fatal error
can come before it, or in a process that never gets that far: the English compiled into player_text.c must appear
then. The other half holds each buffer the moved texts are written into against the pseudo-locale, a third longer."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import player_text  # noqa: E402
import test_hardcoded_text as hardcoded  # noqa: E402
from probekit import cc, source  # noqa: E402

PROBE = r"""
#include <stdio.h>
#include <string.h>
#include "PLAYER_TEXT_H"
#include "TRANSLATION_H"

/* one line of output each, whatever line breaks the text has */
static void line(const char *text)
{
	for (; *text; text++)
	{
		if (*text == '\n' || *text == '\r')
			printf(*text == '\n' ? "\\n" : "\\r");
		else
			putchar(*text);
	}
	puts("");
}

int main(int count, char **arguments)
{
	static const struct halo_menu_translation table[] = { { "code.fatal.sdl", "SDL-Start: {error}" }, { "code.probe.copy", "kopiert" } };
	char out[128], tiny[4];
	int entry;

	/* no argument: nobody has chosen a language, as before the catalog is read */
	if (count > 1)
		player_text_use_language(arguments[1], table, 2);
	for (entry = 0; entry < NUMBER_OF_PLAYER_TEXTS; entry++)
		line(player_text(entry));
	player_text_fill(out, sizeof(out), _text_fatal_sdl, PLAYER_TEXT_STRING("error", "no video"));
	line(out);
	player_text_copy(out, sizeof(out), "code.probe.copy", "copied");
	line(out);
	player_text_copy(out, sizeof(out), "code.probe.missing", "missing");
	line(out);
	printf("%zu ", player_text_copy(tiny, sizeof(tiny), "code.probe.missing", "missing"));
	line(tiny);
	return 0;
}
"""


@pytest.fixture(scope='module')
def run():
    if not cc.available():
        pytest.skip('no C compiler')
    with tempfile.TemporaryDirectory() as folder:
        program, binary = Path(folder) / 'early_text.c', Path(folder) / 'early_text'
        program.write_text(PROBE.replace('PLAYER_TEXT_H', str(ROOT / 'port/linux/include/halo_player_text.h'))
                          .replace('TRANSLATION_H', str(ROOT / 'port/linux/src/translation.h')))
        cc.build([program], output=binary, std='c11')
        yield lambda *arguments: subprocess.run([binary, *arguments], check=True, capture_output=True,
                                                  encoding='utf-8').stdout.splitlines()


ENTRIES = player_text.entries()


def test_every_text_is_there_before_a_language_is_chosen(run):
    lines = run()
    assert lines[:len(ENTRIES)] == [text.replace('\r', '\\r').replace('\n', '\\n') for text in ENTRIES.values()]
    assert lines[len(ENTRIES):] == ['SDL initialization: no video', 'copied', 'missing', '7 mis']


def test_the_language_moves_the_failure_text_and_copies(run):
    lines = run('de')[len(ENTRIES):]
    assert lines == ['SDL-Start: no video', 'kopiert', 'missing', '7 mis']
    lines = run('en-XA')
    assert all(line.startswith('[') and line.endswith(']') for line in lines[:len(ENTRIES) + 3])


# the buffers the moved texts are filled into: file, function, buffer, the entries that go there, and the longest
# values (map and file names, the system's own reasons)
ROOM = [
    ('port/ios/host/host_crash.c', 'host_map_load_failed', 'shown', ['code.fatal.level_not_loaded'], 64),
    ('port/ios/host/host_main.m', 'host_fatal', 'text', ['code.fatal.'], 256),
    ('port/linux/src/gl_functions.c', 'gl_function_missing', 'shown', ['code.fatal.gl_function'], 64),
    ('port/linux/game/network_away.c', 'network_away_update', 'text', ['code.away.'], 32),
    ('port/linux/game/map_share.c', 'download_offered', 'reason', ['code.map_share.no_space'], 20),
    ('source/networking/network_client_manager.c', 'show_join_refusal', 'title', ['code.join_refusal.title'], 8),
    ('source/networking/network_client_manager.c', 'show_join_refusal', 'message', ['code.join_refusal.'], 40),
    ('source/networking/network_client_manager.c', 'network_game_client_advertised_game_compatible', 'message',
     ['code.join_refusal.'], 40),
    ('source/cache/cache_files.c', 'cache_files_show_multiplayer_unavailable', 'message',
     ['code.multiplayer.map_unsupported', 'code.multiplayer.maps_unsupported'], 32),
    ('port/ios/host/host_import.m', 'importImage', 'error', ['code.disc_image.'], 255),
]


def buffer_size(file, function, name):
    """The elements of the one array called `name` that `function` declares."""
    sizes = set(re.findall(rf'\w\s+{name}\[(\d+)\]', source.mask(source.body(file, function))))
    assert len(sizes) == 1, (file, function, name, sizes)
    return int(sizes.pop())


def too_long(lines, prefixes, size, value):
    """The entries whose pseudo-locale text, with values of `value` bytes, does not fit `size` with its end."""
    found = [(entry, line) for entry, line in zip(ENTRIES, lines) if entry.startswith(tuple(prefixes))]
    assert found, prefixes
    return [entry for entry, line in found
            if len(player_text.PLACEHOLDER.sub('x' * value, line).encode()) >= size]


@pytest.mark.parametrize('file, function, name, prefixes, value', ROOM, ids=[f'{row[1]}-{row[2]}' for row in ROOM])
def test_the_pseudo_locale_fits_the_buffers(run, file, function, name, prefixes, value):
    assert not too_long(run('en-XA'), prefixes, buffer_size(file, function, name), value)


def test_a_buffer_too_small_is_reported(run):
    assert too_long(run('en-XA'), ['code.fatal.level_not_loaded'], 100, 8) == ['code.fatal.level_not_loaded']


HUD_CALL = re.compile(r'\bhud_print_message\s*\(([^;]*)\);')
TEXT_ID = re.compile(r'\b_text_\w+')


def hud_texts(text):
    """The catalog entries (`_text_...`) a C file's functions give the HUD's message line: those a `hud_print_message`
    call names, or, when it is given a variable, every one its function names."""
    found = set()
    for name, start, _, end in source.definitions(text):
        body = text[start:end]
        for call in HUD_CALL.finditer(source.mask(body)):
            found.update(TEXT_ID.findall(call.group(1)) or TEXT_ID.findall(body))
    return found


def longest_hud_text(english):
    """Its characters with the longest machine name and the longest wait."""
    name = buffer_size('port/linux/game/network_away.c', 'network_away_update', 'name') - 1
    seconds = len(source.macro('port/linux/src/p2p_away.h', 'P2P_AWAY_MAXIMUM_SECONDS').split()[-1])
    longest = {'{player}': 'W' * name, '{seconds}': '9' * seconds}
    return len(player_text.PLACEHOLDER.sub(lambda match: longest[match.group()], english))


def hud_room():
    """The characters the message line keeps, without the end."""
    kept = source.structure('source/interface/hud_messaging.c', 'hud_message_definition')
    return int(re.search(r'wchar_t text\[(\d+)\]', kept).group(1)) - 1


def test_every_hud_message_fits_with_the_longest_name_and_number(run):
    ids = {'_text_' + entry.removeprefix('code.').replace('.', '_'): line for entry, line in zip(ENTRIES, run())}
    shown = set().union(*(hud_texts(text) for name, text in hardcoded.sources()
                          if name.endswith('.c') and 'hud_print_message' in text))
    assert {'_text_away_player_waiting', '_text_saves_failed_play'} <= shown <= ids.keys()
    long = {entry: longest_hud_text(ids[entry]) for entry in shown if longest_hud_text(ids[entry]) > hud_room()}
    assert not long, f'the HUD keeps {hud_room()} characters: {long}'


HUD_SAMPLE = """
static void told(short player)
{
	hud_print_message(player, player_text_wide(_text_named));
	log_line(_text_not_shown);
}
static void filled(short player)
{
	player_text_fill_wide(text, 62, _text_filled);
	hud_print_message(player, text);
}
"""


def test_a_hud_message_too_long_is_reported():
    assert hud_texts(HUD_SAMPLE) == {'_text_named', '_text_filled'}
    assert longest_hud_text("{player}'s game is in the background: waiting up to {seconds} seconds") > hud_room()


def test_a_long_hud_message_has_an_end():
    calls = source.called_names(source.body('source/interface/hud_messaging.c', 'hud_print_message'))
    assert 'ustrncpy_terminated' in calls and 'ustrncpy' not in calls


if __name__ == '__main__':
    raise SystemExit(pytest.main([__file__, '--quiet']))
