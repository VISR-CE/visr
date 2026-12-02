"""A saved game the host's writer made is one the game's own reader takes.

The class of bug: two pieces of code that must agree on a file's layout and checksum, tested apart. The host writes
a profile's saved game (port/runtime/save_writer.c: its worker at a checkpoint, and Save and Quit) and computes the
checksum itself, from port/runtime/saved_game_image.h; the game reads the file back with
game_state_read_header_from_persistent_storage and source/memory/crc.c when a campaign is resumed. A writer whose
checksum, header offset or byte order drifted would pass its own tests and leave every player with "saved game is
damaged". Here the real writer writes real files and the game's real reader and checksum read them."""
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

PREAMBLE = r"""
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "save_writer.h"
#include "saved_game_image.h"
/* the game is a 32-bit program: its long is 32 bits, in the header's layout and in the checksum */
#define long int
typedef int boolean;
typedef unsigned char byte;
typedef void *HANDLE;
#define TRUE 1
#define FALSE 0
#define INVALID_HANDLE_VALUE ((HANDLE)(intptr_t)-1)
#define INVALID_SET_FILE_POINTER 0xffffffffu
#define FILE_BEGIN SEEK_SET
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define NUMBEROF(array) (sizeof(array) / sizeof(*(array)))
#define match_assert(file, line, condition) assert(condition)
#define match_vassert(file, line, condition, message) assert(condition)
#define csprintf(buffer, ...) (snprintf(buffer, sizeof(buffer), __VA_ARGS__), buffer)
#define _error_silent 2
static char temporary[256], saved_game_path[1024];
static int deletes;
static void error(int priority, const char *format, ...) { (void)priority; (void)format; }
static void sound_idle(void) { }
static void delete_persistent_storage(void) { deletes++; }
static unsigned GetLastError(void) { return 0; }
/* the profile's saved game, as the game opens it to resume */
static HANDLE game_state_open_persistent_storage(char *path)
{
	FILE *file = fopen(saved_game_path, "rb");

	(void)path;
	return file ? (HANDLE)file : INVALID_HANDLE_VALUE;
}
static unsigned SetFilePointer(HANDLE file, int offset, void *high, int origin)
{
	(void)high;
	return fseek(file, offset, origin) == 0 ? (unsigned)offset : INVALID_SET_FILE_POINTER;
}
static boolean ReadFile(HANDLE file, void *data, unsigned size, unsigned long *read, void *overlapped)
{
	(void)overlapped;
	*read = (unsigned)fread(data, 1, size, file);
	return TRUE;
}
static boolean CloseHandle(HANDLE file) { return fclose(file) == 0; }
"""

MAIN = r"""
enum { IMAGE_SIZE = 300 * 1024 + 77 };   /* several of the reader's pieces, the last one short */

static byte *make_image(const char *map, int seed)
{
	byte *image = malloc(IMAGE_SIZE);
	struct game_state_header *header = (struct game_state_header *)image;
	int index;

	for (index = 0; index < IMAGE_SIZE; index++)
		image[index] = (byte)(index * 7 + seed);
	memset(header, 0, sizeof(*header));
	strcpy(header->map_name, map);
	strcpy(header->build_number, "01.10.12.2276");
	header->difficulty = 2;
	/* (whatever the game left in the field: the writer computes its own) */
	header->checksum = 0x12345678;
	return image;
}

/* the game's check of a saved game before it offers to resume it */
static boolean reads(const char *map, boolean *corrupted)
{
	struct game_state_header header;
	boolean read = game_state_read_header_from_persistent_storage(&header, &header.checksum, sizeof(header), IMAGE_SIZE, corrupted);

	return read && !strcmp(header.map_name, map) && header.difficulty == 2;
}

int main(int argc, char **argv)
{
	char session[1024], folder[1024];
	byte *first = make_image("a30", 1), *second = make_image("b30", 2);
	boolean corrupted = TRUE;
	FILE *file;

	assert(argc == 2 && sizeof(struct game_state_header) == SAVED_GAME_HEADER_SIZE);
	snprintf(session, sizeof(session), "%s/z/savegame.bin", argv[1]);
	snprintf(folder, sizeof(folder), "%s/u/UDATA/C7201D882DAE", argv[1]);
	snprintf(saved_game_path, sizeof(saved_game_path), "%s/savegame.bin", folder);
	save_writer_start(NULL, NULL);

	/* a checkpoint: the worker thread writes the kept copy */
	assert(save_writer_checkpoint_store(first, IMAGE_SIZE, session, saved_game_path));
	assert(save_writer_wait(120) && save_writer_replaced_count() == 1);
	assert(reads("a30", &corrupted) && !corrupted);

	/* Save and Quit: written before the call returns, over the checkpoint's */
	assert(save_writer_write_now(session, saved_game_path, second, IMAGE_SIZE));
	assert(reads("b30", &corrupted) && !corrupted);

	/* the next checkpoint, over that */
	assert(save_writer_checkpoint_store(first, IMAGE_SIZE, session, saved_game_path));
	assert(save_writer_wait(120) && reads("a30", &corrupted) && !corrupted);

	/* and the reader does tell a damaged file: one byte changed far from the header */
	file = fopen(saved_game_path, "r+b");
	assert(file && fseek(file, IMAGE_SIZE / 2, SEEK_SET) == 0 && fputc(first[IMAGE_SIZE / 2] ^ 1, file) != EOF && fclose(file) == 0);
	assert(!reads("a30", &corrupted) && corrupted && !deletes);
	free(first); free(second);
	puts("the game reads what the writer wrote");
	return 0;
}
"""


def build(folder, writer=ROOT / "port/runtime/save_writer.c"):
    state = (ROOT / "source/saved games/game_state.h").read_text(encoding="latin-1")
    xbox = (ROOT / "source/saved games/game_state_xbox.c").read_text(encoding="latin-1")
    crc = (ROOT / "source/memory/crc.c").read_text(encoding="latin-1")
    game = "\n".join([
        probe_source.structure_in(state, "game_state_header") + ";",
        probe_source.structure_in(crc, "crc_globals") + ";",
        "static struct crc_globals crc_globals;",
        *(probe_source.function_in(crc, name) for name in ("crc_new", "build_crc_table", "crc_checksum_buffer")),
        *(probe_source.function_in(xbox, name) for name in ("game_state_header_terminate",
                                                            "game_state_read_header_from_persistent_storage")),
    ])
    source = folder / "probe.c"
    source.write_text(PREAMBLE + game + MAIN)
    assert cc.available(), "clang is required for the saved game reader test"
    return cc.build([source, writer], output=folder / "probe", std="gnu11", includes=[ROOT / "port/runtime"],
                    libs=["pthread"], relaxed=["unused-function", "unused-parameter", "unused-variable"])


def play(probe, folder):
    (folder / "z").mkdir(parents=True)
    (folder / "u/UDATA/C7201D882DAE").mkdir(parents=True)
    return subprocess.run([str(probe), str(folder)], capture_output=True, text=True)


def test_the_game_reads_a_saved_game_the_writer_made(tmp_path):
    result = play(build(tmp_path), tmp_path / "save")
    assert result.returncode == 0, result.stderr
    assert not list((tmp_path / "save/z").iterdir())


@pytest.mark.parametrize("before, after", [
    # the worker's checksum, and Save and Quit's
    ("put_u32(checksum, crc);", "put_u32(checksum, crc + 1);"),
    ("put_u32(checksum, saved_game_image_checksum(image, size));", "put_u32(checksum, ~saved_game_image_checksum(image, size));"),
])
def test_the_probe_catches_a_writer_whose_checksum_the_game_refuses(tmp_path, before, after):
    writer = tmp_path / "save_writer.c"
    writer.write_text(probe_source.mutated((ROOT / "port/runtime/save_writer.c").read_text(), before, after))
    assert play(build(tmp_path, writer), tmp_path / "save").returncode != 0
