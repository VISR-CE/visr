"""Custom Edition's two large buffers stay inside what the game's allocator takes.

The allocator refuses a block of DEBUG_MEMORY_MAXIMUM_ALLOCATION_BYTES (0x10000000, source/cseries/cseries.h) or more:
a checked build halts, any other build gets NULL. Both limits derive from it, and both are probed on the real code:
  - the decoded-sound buffer grows in steps within a region of exactly that size, so a need within the last step
    used to ask for exactly the limit (`decoded_reserve`);
  - the model data is read into one block a byte longer than itself, so a map with 0xFFFFFFF bytes of it or more is
    refused (`custom_edition_cache_models_convert`, over the game's real heap). cache_file_formats.c, which does not
    see cseries.h, refuses the same size while it examines the file (tools/test_cache_file_formats.py), and a
    compile-time check in custom_edition_cache.c keeps the two numbers in step.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402
from test_allocator_class import PRELUDE as HEAP_PRELUDE, heap_source  # noqa: E402

SOUNDS = "port/linux/game/custom_edition_sounds.c"
CACHE = "port/linux/game/custom_edition_cache.c"
LIMIT_MACRO = probe_source.macro("source/cseries/cseries.h", "DEBUG_MEMORY_MAXIMUM_ALLOCATION_BYTES")

SOUND_PRELUDE = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NONE (-1)
typedef unsigned char byte;
''' + LIMIT_MACRO + "\n" + probe_source.macro(SOUNDS, "DECODED_GROWTH") + "\n" \
    + probe_source.macro(SOUNDS, "DECODED_MAXIMUM_BYTES") + r'''
static struct { byte *decoded; unsigned long decoded_bytes, decoded_capacity, decoded_limit; } custom_edition_sounds_globals;
static unsigned long largest_request;
/* the game's realloc: a request of the limit or more gives NULL, and nothing is allocated for the others */
static void *fake_realloc(void *pointer, unsigned long size) {
    (void)pointer;
    if (size > largest_request) largest_request = size;
    return size >= DEBUG_MEMORY_MAXIMUM_ALLOCATION_BYTES ? NULL : (void *)1;
}
#define realloc fake_realloc
'''

SOUND_TESTS = r'''
int main(void) {
    custom_edition_sounds_globals.decoded_limit = DEBUG_MEMORY_MAXIMUM_ALLOCATION_BYTES; /* the region it gets */
    /* the last whole step below the limit is granted */
    custom_edition_sounds_globals.decoded_bytes = DECODED_MAXIMUM_BYTES - DECODED_GROWTH;
    assert(decoded_reserve(DECODED_GROWTH) == (long)(DECODED_MAXIMUM_BYTES - DECODED_GROWTH));
    assert(largest_request == DECODED_MAXIMUM_BYTES);
    /* a need into the last step used to round up to exactly the limit, which the allocator refuses: it is refused
       before it asks, and the block already held is left alone */
    custom_edition_sounds_globals.decoded_bytes = DECODED_MAXIMUM_BYTES;
    assert(decoded_reserve(1) == NONE);
    assert(largest_request == DECODED_MAXIMUM_BYTES);
    puts("PASS: the decoded-sound buffer never asks the game's allocator for its limit");
    return 0;
}
'''

CACHE_STUBS = r'''
#include <stdint.h>
''' + probe_source.macro("port/linux/game/cache_file_formats.h", "CACHE_FILE_MODEL_DATA_MAXIMUM_BYTES") + r'''
#define malloc(size) debug_malloc_sized(size, FALSE, "custom_edition_cache.c", 1)
#define free(pointer) debug_free(pointer, "custom_edition_cache.c", 2)
#define _error_silent 0
static int errors, converted, reads;
#define error(level, ...) (errors++)
struct custom_edition_file { struct { void *context; boolean (*read)(void *, unsigned long, unsigned long, void *); } source; };
static struct { struct custom_edition_file map; } custom_edition_cache_globals;
struct custom_edition_load_report { uint32_t model_data_offset, model_data_bytes, tag_data_bytes, resource_tag_bytes; };
static boolean read_nothing(void *context, unsigned long offset, unsigned long bytes, void *buffer) {
    (void)context; (void)offset; (void)bytes; (void)buffer; reads++; return TRUE;
}
static boolean custom_edition_models_convert(uint8_t *tag_cache, unsigned long bytes,
        struct custom_edition_load_report const *report, byte *model_data) {
    (void)tag_cache; (void)bytes; (void)report; (void)model_data; converted++; return TRUE;
}
'''

CACHE_TESTS = r'''
int main(void) {
    struct custom_edition_load_report report = {0, 0, 0, 0};
    custom_edition_cache_globals.map.source.read = read_nothing;
    /* the most the parser lets through: the block is a byte longer, and the real heap takes it */
    report.model_data_bytes = CACHE_FILE_MODEL_DATA_MAXIMUM_BYTES - 1;
    assert(custom_edition_cache_models_convert(NULL, &report) == TRUE);
    assert(converted == 1 && reads == 1 && errors == 0 && halts == 0 && debug_memory_globals.current_heap_size == 0);
    /* the least it refuses: no allocation is made, so nothing halts and nothing is left held */
    report.model_data_bytes = CACHE_FILE_MODEL_DATA_MAXIMUM_BYTES;
    assert(custom_edition_cache_models_convert(NULL, &report) == FALSE);
    assert(converted == 1 && reads == 1 && errors == 1 && halts == 0 && debug_memory_globals.current_heap_size == 0);
    /* a size that wraps when one is added is refused too */
    report.model_data_bytes = 0xFFFFFFFFu;
    assert(custom_edition_cache_models_convert(NULL, &report) == FALSE);
    assert(converted == 1 && errors == 2 && halts == 0 && debug_memory_globals.current_heap_size == 0);
    puts("PASS: model data at the parser's limit allocates; one more byte is refused without halting");
    return 0;
}
'''


def build_and_run(code, tmp_path, name, **options):
    path, binary = tmp_path / f"{name}.c", tmp_path / name
    path.write_text(code)
    cc.build([path], output=binary, std="gnu11", **options)
    run = subprocess.run([str(binary)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


def test_decoded_sound_buffer_stays_under_the_allocators_limit(tmp_path):
    code = SOUND_PRELUDE + probe_source.function(SOUNDS, "decoded_reserve") + SOUND_TESTS
    build_and_run(code, tmp_path, "decoded", sanitize=True)


def test_model_data_allocation_at_the_parsers_limit(tmp_path):
    # (the check custom_edition_cache.c makes at compile time, made here too: the parser's limit is one under the allocator's)
    check = ("typedef char parser_limit_is_one_under_the_allocators"
             "[CACHE_FILE_MODEL_DATA_MAXIMUM_BYTES + 1 == DEBUG_MEMORY_MAXIMUM_ALLOCATION_BYTES ? 1 : -1];\n")
    code = (HEAP_PRELUDE + heap_source() + CACHE_STUBS + check
            + probe_source.function(CACHE, "custom_edition_cache_models_convert") + CACHE_TESTS)
    build_and_run(code, tmp_path, "models", relaxed=["unused-function", "unused-variable", "format"],
                  options=["-fno-sanitize=alignment", "-pthread"], sanitize=True)
