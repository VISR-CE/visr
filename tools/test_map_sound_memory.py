"""The memory and time a map's Ogg Vorbis sounds can use are limited (`vorbis_read`, custom_edition_sounds.c).

The decoder gets one buffer of VORBIS_DECODER_BYTES for a stream, and it is freed on every way out, whether the stream is
decoded (`vorbis_decode`) or only asked its length (`samples_declared_frames`). The real functions and the real decoder (port/third_party/stb_vorbis) run here over small streams made below, with an allocator that counts.
"""
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

SOUNDS = "port/linux/game/custom_edition_sounds.c"
DECODER = "port/third_party/stb_vorbis/stb_vorbis.c"
CONSTANTS = ("VORBIS_GROWTH_FRAMES", "VORBIS_DECODER_BYTES", "MAXIMUM_FRAMES", "MAXIMUM_SAMPLE_RATE",
             "SOUND_COMPRESSION_NONE", "SOUND_COMPRESSION_XBOX_ADPCM", "SOUND_COMPRESSION_OGG_VORBIS", "ADPCM_BLOCK_SAMPLES",
             "ADPCM_BLOCK_BYTES")
LENGTH_READS = 50  # a length is read this many times in that time
SECONDS = 60  # the time a stream may take: each takes well under one

PRELUDE = r'''
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static size_t held, most_held;
/* the size is kept in front of each block */
static void *counted_realloc(void *pointer, size_t size) {
    size_t *block = pointer ? (size_t *)((char *)pointer - 16) : NULL;
    if (block) held -= *block;
    block = realloc(block, size + 16);
    if (!block) abort();
    *block = size;
    held += size;
    if (held > most_held) most_held = held;
    return (char *)block + 16;
}
static void *counted_malloc(size_t size) { return counted_realloc(NULL, size); }
static void counted_free(void *pointer) {
    if (!pointer) return;
    held -= *(size_t *)((char *)pointer - 16);
    free((char *)pointer - 16);
}
#define malloc counted_malloc
#define realloc counted_realloc
#define free counted_free
'''

GAME = r'''
typedef unsigned char byte;
typedef int boolean;
#undef TRUE
#undef FALSE
#define TRUE 1
#define FALSE 0
#define _error_silent 0
static int log_lines;
static void log_line(int level, char const *format, ...) {
    va_list list;
    (void)level;
    va_start(list, format); vprintf(format, list); va_end(list);
    puts("");
    log_lines++;
}
#define error log_line
'''

MAIN = r'''
int main(int argc, char **argv) {
    static byte data[0x20000];
    FILE *file = fopen(argv[2], "rb");
    long size = (long)fread(data, 1, sizeof(data), file), index;
    struct frames frames = { 0 };
    boolean decoded;
    fclose(file);
    if (!strcmp(argv[1], "own")) {
        /* the decoder allocating for itself, so that the sanitizer sees each of its blocks */
        int status = 0, count, total = 0;
        static short samples[2 * 8192];
        stb_vorbis *vorbis = stb_vorbis_open_memory(data, (int)size, &status, NULL);
        if (!vorbis) return 3;
        while ((count = stb_vorbis_get_frame_short_interleaved(vorbis, stb_vorbis_get_info(vorbis).channels, samples, 2 * 8192)) > 0) {
            for (index = 0; index < count * stb_vorbis_get_info(vorbis).channels; index++) printf("sample %d\n", samples[index]);
            total += count;
        }
        stb_vorbis_close(vorbis);
        printf("frames %d\n", total);
        return total > 0 ? 0 : 4;
    }
    if (!strcmp(argv[1], "tight")) {
        /* a buffer of each size, from none to more than enough: the stream is refused at the start or decoded whole */
        int bytes, refused = 0, whole = 0;
        static short samples[16 * 8192];
        for (bytes = 1024; bytes <= 0x20000; bytes += 512) {
            int status = 0, packets = 0;
            stb_vorbis_alloc memory = { malloc(bytes), bytes };
            stb_vorbis *vorbis = stb_vorbis_open_memory(data, (int)size, &status, &memory);
            if (!vorbis) refused++;
            else {
                while (stb_vorbis_get_frame_short_interleaved(vorbis, 16, samples, 16 * 8192) > 0) packets++;
                if (packets) whole++;
                stb_vorbis_close(vorbis);
            }
            free(memory.alloc_buffer);
        }
        printf("refused %d whole %d of %d\n", refused, whole, (0x20000 - 1024) / 512 + 1);
        return 0;
    }
    if (!strcmp(argv[1], "length")) {
        double length = 0.0;
        long rate = 0;
        for (index = 0; index < LENGTH_READS; index++)
            length = samples_declared_frames(data, size, SOUND_COMPRESSION_OGG_VORBIS, 1, &rate);
        printf("length %.0f rate %ld logged %d held %zu most %zu\n", length, rate, log_lines, held, most_held);
        return 0;
    }
    decoded = vorbis_decode(data, size, &frames);
    for (index = 0; decoded && index < frames.count * frames.channels; index++) printf("sample %d\n", frames.samples[index]);
    frames_free(&frames);
    printf("decoded %d logged %d held %zu most %zu\n", decoded, log_lines, held, most_held);
    return 0;
}
'''


# ---------- the streams

class Bits:
    def __init__(self):
        self.value = self.count = 0

    def put(self, value, width):
        self.value |= (value & ((1 << width) - 1)) << self.count
        self.count += width

    def bytes(self):
        return self.value.to_bytes((self.count + 7) // 8, "little")


def checksum(data):
    value = 0
    for byte in data:
        value ^= byte << 24
        for _ in range(8):
            value = ((value << 1) ^ (0x04C11DB7 if value >> 31 else 0)) & 0xFFFFFFFF
    return value


def page(number, flags, granule, packets):
    sizes = b"".join(b"\xff" * (len(packet) // 255) + bytes([len(packet) % 255]) for packet in packets)
    data = (b"OggS" + bytes([0, flags]) + struct.pack("<QIII", granule, 1, number, 0) + bytes([len(sizes)]) + sizes
            + b"".join(packets))
    return data[:22] + struct.pack("<I", checksum(data)) + data[26:]


def book(entries, dimensions, length=1, lookup=0):
    """A code book whose entries all have codes of `length` bits; with a `lookup`, its values are 2^-10 and 2^-9."""
    def write(bits):
        bits.put(0x564342, 24)
        bits.put(dimensions, 16)
        bits.put(entries, 24)
        bits.put(1, 1)
        bits.put(length - 1, 5)
        bits.put(entries, entries.bit_length())
        bits.put(lookup, 4)
        if lookup:
            count = entries * dimensions
            if lookup == 1:
                count = 0
                while (count + 1) ** dimensions <= entries:
                    count += 1
            bits.put(0x61400001, 32)
            bits.put(0x61400001, 32)
            bits.put(0, 4)
            bits.put(0, 1)
            for index in range(count):
                bits.put(index & 1, 1)
    return write


def book_with_a_long_code(bits):
    """2^24 - 1 entries of which few have codes, the first a code of 32 bits, which the decoder does not take."""
    bits.put(0x564342, 24)
    bits.put(1, 16)
    bits.put((1 << 24) - 1, 24)
    for value, width in ((0, 1), (1, 1), (1, 1), (31, 5)):
        bits.put(value, width)


def stream(books, residues, channels=1):
    """Three packets of ones after the headers. `residues`: (type, begin, end, part size, class book, a book per class),
    each in a part of the mapping of its own; every channel is in the first part."""
    bits = Bits()
    bits.put(5, 8)
    for byte in b"vorbis":
        bits.put(byte, 8)
    bits.put(len(books) - 1, 8)
    for write in books:
        write(bits)
    bits.put(0, 6 + 16)
    for value, width in ((0, 6), (1, 16), (0, 5), (0, 2), (7, 4)):  # one floor of two points
        bits.put(value, width)
    bits.put(len(residues) - 1, 6)
    for kind, begin, end, part, class_book, class_books in residues:
        for value, width in ((kind, 16), (begin, 24), (end, 24), (part - 1, 24), (len(class_books) - 1, 6), (class_book, 8)):
            bits.put(value, width)
        for _ in class_books:
            bits.put(1, 3 + 1)
        for index in class_books:
            bits.put(index, 8)
    bits.put(0, 6 + 16)
    if len(residues) > 1:
        bits.put(1, 1)
        bits.put(len(residues) - 1, 4)
    else:
        bits.put(0, 1)
    bits.put(0, 1 + 2)
    if len(residues) > 1:
        bits.put(0, 4 * channels)
    for index in range(len(residues)):
        bits.put(0, 8 + 8)
        bits.put(index, 8)
    bits.put(0, 6 + 1 + 40)
    bits.put(1, 1)
    identification = b"\1vorbis" + struct.pack("<IBIiii", 0, channels, 22050, 0, 0, 0) + bytes([0x88, 1])
    comment = b"\3vorbis" + struct.pack("<II", 0, 0) + b"\1"
    audio = [b"\xfe" + b"\xff" * 250] * 3
    return page(0, 2, 0, [identification]) + page(1, 0, 0, [comment, bits.bytes()]) + page(2, 4, 1 << 40, audio)


CLASSES = book(2, 1)
STREAMS = {
    "ordinary": stream([CLASSES, book(2, 2, lookup=2)], [(1, 0, 128, 32, 0, [1])]),
    "ordinary_stereo": stream([CLASSES, book(2, 2, lookup=2)], [(2, 0, 256, 32, 0, [1])], channels=2),
    # one vector from an odd place, whose last entry is used at the end of the channels' buffers
    "odd_start": stream([CLASSES, book(2, 2, lookup=2)], [(2, 1, 256, 255, 0, [1])], channels=2),
    # the most memory while decoding: a residue of all the channels together, in parts of one value
    "small_parts": stream([CLASSES, book(2, 1, lookup=2)], [(2, 0, 256, 1, 0, [1])], channels=16),
    "large_books": stream([CLASSES] + [book(1 << 20, 16, 20, lookup=1)] * 4, [(1, 0, 128, 32, 0, [1])]),
    "refused_book": stream([book_with_a_long_code, CLASSES], [(1, 0, 128, 32, 0, [1])]),
    "empty_value_book": stream([CLASSES, book(0, 0)], [(0, 0, 128, 32, 0, [1])]),
    "empty_class_book": stream([CLASSES, book(2, 2, lookup=2), book(0, 0)],
                               [(1, 0, 128, 32, 0, [1]), (0, 0, 128, 32, 2, [1])]),
}
# possible pages of up to 64 KB, one every seven bytes, none of them a page: more than the 64 KB searched for the last page
STREAMS["overlapping_pages"] = STREAMS["ordinary"] + b"OggS\0\xff\xff" * 10000
# every fourth sample of "ordinary", as the decoder gave them before it had a buffer of a fixed size
ORDINARY_SAMPLES = (
    45, 47, 49, 51, 54, 57, 61, 66, 71, 78, 86, 96, 110, 133, 178, 320, -1785, -145, -48, -12, 6, 17, 25, 30,
    34, 36, 39, 40, 41, 42, 43, 44)


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("map_sound_memory")
    code = "\n".join([
        PRELUDE, f'#include "{ROOT / DECODER}"', GAME, *(probe_source.macro(SOUNDS, name) for name in CONSTANTS),
        f"#define LENGTH_READS {LENGTH_READS}",
        probe_source.structure(SOUNDS, "frames"), probe_source.structure(SOUNDS, "vorbis_length"), *(probe_source.function(SOUNDS, name) for name in
                                                    ("frames_free", "frames_allocate", "vorbis_read", "vorbis_read_frames",
                                                     "vorbis_decode", "vorbis_read_length", "samples_declared_frames")), MAIN])
    path = folder / "probe.c"
    path.write_text(code)
    binary = cc.build([path], output=folder / "probe", quiet=True, sanitize=True, options=["-fwrapv"])

    def run(mode, name):
        stream_path = folder / f"{name}.ogg"
        stream_path.write_bytes(STREAMS[name])
        result = subprocess.run([str(binary), mode, str(stream_path)], capture_output=True, text=True, timeout=SECONDS)
        assert result.returncode == 0, result.stdout[-500:] + result.stderr[-3000:]
        return result.stdout
    return run


def samples(output):
    return [int(value) for value in re.findall(r"^sample (-?\d+)$", output, re.M)]


def outcome(output):
    return tuple(map(int, re.search(r"decoded (\d) logged (\d+) held (\d+) most (\d+)", output).groups()))


@pytest.mark.parametrize("name", ["ordinary", "ordinary_stereo", "odd_start"])
def test_a_sound_decodes_to_the_same_samples_in_the_fixed_buffer(probe, name):
    output = probe("game", name)
    decoded, logged, held, _ = outcome(output)
    assert (decoded, logged, held) == (1, 0, 0)
    assert any(samples(output)) and samples(output) == samples(probe("own", name))


def test_an_ordinary_sound_keeps_its_samples(probe):
    found = samples(probe("game", "ordinary"))[::4]
    assert len(found) == len(ORDINARY_SAMPLES)
    assert all(abs(a - b) <= 1 for a, b in zip(found, ORDINARY_SAMPLES)), found


@pytest.mark.parametrize("name", ["large_books", "refused_book"])
def test_a_sound_that_needs_more_memory_is_skipped_with_a_log_line(probe, name):
    output = probe("game", name)
    decoded, logged, held, most = outcome(output)
    limit = probe_source.constant(SOUNDS, "VORBIS_DECODER_BYTES")
    assert (decoded, logged, held) == (0, 1, 0)
    assert most == int(limit, 0)
    assert "skipped an Ogg Vorbis sound that needs more than 2048 KB" in output


@pytest.mark.parametrize("name", ["empty_value_book", "empty_class_book"])
def test_a_sound_with_an_empty_code_book_is_refused(probe, name):
    assert outcome(probe("game", name))[:3] == (0, 0, 0)


@pytest.mark.parametrize("name", ["ordinary", "ordinary_stereo", "small_parts"])
def test_a_buffer_of_any_size_refuses_a_sound_or_decodes_it(probe, name):
    refused, whole, sizes = map(int, re.search(r"refused (\d+) whole (\d+) of (\d+)", probe("tight", name)).groups())
    assert refused and whole and refused + whole == sizes


@pytest.mark.parametrize("name, frames, rate", [
    ("ordinary", 0xFFFFFFFE, 22050),  # (its last page says 2^40, more than the decoder counts to)
    ("small_parts", 0xFFFFFFFE, 22050),
    ("large_books", 0, 0),
    ("refused_book", 0, 0),
    ("overlapping_pages", 0, 22050),
])
def test_the_length_of_a_sound_is_read_in_the_fixed_buffer(probe, name, frames, rate):
    found = re.search(r"length (\d+) rate (\d+) logged (\d+) held (\d+) most (\d+)", probe("length", name))
    limit = int(probe_source.constant(SOUNDS, "VORBIS_DECODER_BYTES"), 0)
    assert tuple(map(int, found.groups())) == (frames, rate, 0, 0, limit)
