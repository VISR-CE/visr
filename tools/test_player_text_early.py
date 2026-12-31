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
from probekit import cc  # noqa: E402

PROBE = r"""
#include <stdio.h>
#include <string.h>
#include "PLAYER_TEXT_H"
#include "TRANSLATION_H"

static void line(const char *text) { for (; *text; text++) printf(*text == '\n' ? "\\n" : "%c", *text); puts(""); }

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
        source, binary = Path(folder) / 'early_text.c', Path(folder) / 'early_text'
        source.write_text(PROBE.replace('PLAYER_TEXT_H', str(ROOT / 'port/linux/include/halo_player_text.h'))
                          .replace('TRANSLATION_H', str(ROOT / 'port/linux/src/translation.h')))
        cc.build([source], output=binary, std='c11')
        yield lambda *arguments: subprocess.run([binary, *arguments], check=True, capture_output=True,
                                                  encoding='utf-8').stdout.splitlines()


ENTRIES = player_text.entries()


def test_every_text_is_there_before_a_language_is_chosen(run):
    lines = run()
    assert lines[:len(ENTRIES)] == [text.replace('\n', '\\n') for text in ENTRIES.values()]
    assert lines[len(ENTRIES):] == ['SDL initialization: no video', 'copied', 'missing', '7 mis']


def test_the_language_moves_the_failure_text_and_copies(run):
    lines = run('de')[len(ENTRIES):]
    assert lines == ['SDL-Start: no video', 'kopiert', 'missing', '7 mis']
    lines = run('en-XA')
    assert all(line.startswith('[') and line.endswith(']') for line in lines[:len(ENTRIES) + 3])


# the buffers the moved texts are filled into: file, the declaration, the entries that go there, and the longest
# values (map and file names, the system's own reasons)
ROOM = [
    ('port/ios/host/host_crash.c', 'char shown[600];', ['code.fatal.level_not_loaded'], 64),
    ('port/ios/host/host_crash.c', 'char message[1024];', ['code.fatal.'], 256),
    ('port/linux/src/gl_functions.c', 'char shown[256];', ['code.fatal.gl_function'], 64),
    ('port/linux/game/network_away.c', 'wchar_t text[256];', ['code.away.'], 32),
    ('port/linux/game/map_share.c', 'static char reason[320];', ['code.map_share.no_space'], 20),
    ('source/networking/network_client_manager.c', 'char title[80];', ['code.join_refusal.title'], 8),
    ('source/networking/network_client_manager.c', 'char message[600];', ['code.join_refusal.'], 40),
    ('source/cache/cache_files.c', 'char message[600];', ['code.multiplayer.map_unsupported', 'code.multiplayer.maps_unsupported'], 32),
    ('port/ios/host/host_import.m', 'char error[1024]', ['code.disc_image.'], 255),
]


def too_long(lines, prefixes, size, value):
    """The entries whose pseudo-locale text, with values of `value` bytes, does not fit `size` with its end."""
    found = [(entry, line) for entry, line in zip(ENTRIES, lines) if entry.startswith(tuple(prefixes))]
    assert found, prefixes
    return [entry for entry, line in found
            if len(re.sub(r'\{[a-z][a-z0-9_]*\}', 'x' * value, line).encode()) >= size]


@pytest.mark.parametrize('file, declaration, prefixes, value', ROOM, ids=[f'{Path(row[0]).name}-{row[2][0]}' for row in ROOM])
def test_the_pseudo_locale_fits_the_buffers(run, file, declaration, prefixes, value):
    assert declaration in (ROOT / file).read_text(encoding='latin-1'), 'the buffer changed: check its texts again'
    assert not too_long(run('en-XA'), prefixes, int(re.search(r'\[(\d+)\]', declaration)[1]), value)


def test_a_buffer_too_small_is_reported(run):
    assert too_long(run('en-XA'), ['code.fatal.level_not_loaded'], 100, 8) == ['code.fatal.level_not_loaded']


def test_a_long_hud_message_has_an_end():
    source = (ROOT / 'source/interface/hud_messaging.c').read_text(encoding='latin-1')
    assert 'ustrncpy_terminated(message->text, message_text, NUMBEROF(message->text))' in source
    assert not re.search(r'\bustrncpy\(message->text', source)


if __name__ == '__main__':
    raise SystemExit(pytest.main([__file__, '--quiet']))
