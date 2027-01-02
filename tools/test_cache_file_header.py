#!/usr/bin/env python3
"""A map file whose header is not a cache header is refused, instead of halting the game.

The class: a file the player supplies, checked with an assert. `cache_file_header_verify` had one for a file that is to
be loaded (`fatal`), though every caller goes back to the menus when it answers FALSE, as it does for a cache of
another version.

The probe runs the real function. An assert that fires ends the probe as it ends the game.
"""
import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

CACHE_FILES = "source/cache/cache_files.c"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define long int
typedef unsigned char boolean;
typedef unsigned char byte;
static char temporary[256];
enum { _error_silent };
static int reports;
#define error(priority, ...) ((void)(priority), reports++, snprintf(temporary, sizeof(temporary), __VA_ARGS__))
#define csprintf(buffer, ...) (snprintf(buffer, sizeof(buffer), __VA_ARGS__), buffer)
#define match_vassert(file, line, condition, message) \
    do { if (!(condition)) { printf("halt: %s\n", message); fflush(stdout); exit(3); } } while (0)
#define custom_edition_cache_refuse(header, build, name) ((void)(header), (void)(build), (void)(name), FALSE)
'''

MAIN = r'''
int main(int argc, char **argv)
{
    static struct cache_file_header header;
    int const fatal = atoi(argv[2]);
    int answer;

    (void)argc;
    header.header_signature = CACHE_FILE_HEADER_SIGNATURE;
    header.footer_signature = CACHE_FILE_FOOTER_SIGNATURE;
    header.version = 5;
    header.file_length = 0x100000;
    header.tag_data_offset = 0x1000;
    header.tag_data_size = 0x2000;
    strcpy(header.name, "probe");
    if (!strcmp(argv[1], "head")) header.header_signature ^= 1;
    if (!strcmp(argv[1], "foot")) header.footer_signature = 0;
    if (!strcmp(argv[1], "negative")) header.file_length = -1;
    if (!strcmp(argv[1], "long")) header.file_length = 0x11600001;
    if (!strcmp(argv[1], "name")) memset(header.name, 'x', sizeof(header.name));
    if (!strcmp(argv[1], "zeros")) memset(&header, 0, sizeof(header));
    answer = cache_file_header_verify(&header, "probe", (boolean)fatal);
    printf("%d %d\n", answer, reports);
    return 0;
}
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("cache-file-header")
    source = folder / "probe.c"
    real = [probe_source.macro(CACHE_FILES, "CACHE_FILE_HEADER_SIGNATURE"),
            probe_source.macro(CACHE_FILES, "CACHE_FILE_FOOTER_SIGNATURE"),
            probe_source.macro("source/cache/physical_memory_map.h", "TAG_CACHE_SIZE"),
            probe_source.structure(CACHE_FILES, "cache_file_header"),
            probe_source.function(CACHE_FILES, "cache_file_header_verify")]
    source.write_text(PRELUDE + "\n".join(real) + MAIN)
    binary = folder / "probe"
    cc.build([source], output=binary, std="c11", extra_warnings=True, sanitize=True,
             relaxed=["unused-function", "format", "sign-compare", "multichar", "four-char-constants"])
    return binary


def verify(probe, case, fatal):
    done = subprocess.run([str(probe), case, str(fatal)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS,
                          check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    return tuple(int(number) for number in done.stdout.split())


@pytest.mark.parametrize("case", ["head", "foot", "negative", "long", "name", "zeros"])
def test_a_file_that_is_not_a_cache_is_refused(probe, case):
    # (the answer, the lines logged): a file to be loaded is named in the log, one only looked at is not
    assert verify(probe, case, 1) == (0, 1)
    assert verify(probe, case, 0) == (0, 0)


def test_a_cache_is_accepted(probe):
    assert verify(probe, "whole", 1) == (1, 0)
    assert verify(probe, "whole", 0) == (1, 0)
