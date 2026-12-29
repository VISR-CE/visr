"""Every network message the game sends comes back the same, and a damaged one is refused without a stray write.

The classes of bug: a message table whose field sizes no longer add up to the message (the game quits at launch), a
field that does not survive the trip, and bytes from the network trusted for a length. The game's real codec
(source/memory/byte_swapping.c, data_encoding.c, data_packets.c, data_packet_groups.c) is compiled whole, with the real
message table and its encoder and decoder out of source/networking/network_messages.c."""
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

CODEC = ("byte_swapping", "data_encoding", "data_packets", "data_packet_groups")
MESSAGES = "source/networking/network_messages.c"

# fake: the parts of cseries.h the codec uses, with a halt and an engine error turned into a failed probe
CSERIES = r"""
#ifndef FAKE_CSERIES_H
#define FAKE_CSERIES_H
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* the game is a 32-bit program: its long is 32 bits */
#define long int
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef unsigned int dword;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define UNSIGNED_CHAR_MAX 0xFF
#define UNSIGNED_SHORT_MAX 0xFFFF
#define NUMBEROF(array) (sizeof(array) / sizeof(*(array)))
#define FLAG(bit) (1 << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define halt(text) (printf("HALT %s\n", text), exit(3))
#define match_assert(file, line, condition) ((condition) ? (void)0 : (void)halt(#condition))
#define match_vassert(file, line, condition, message) ((condition) ? (void)0 : (void)halt(#condition))
#define display_assert(text, file, line, fatal) halt((text) ? (text) : "display_assert")
#define match_warn(file, line, condition) ((void)(condition))
#define system_exit(code) exit(4)
#define csmemcpy memcpy
#define csmemset memset
#define csstrcpy strcpy
#define csstrncpy strncpy
#define csstrlen strlen
static char temporary[1024];
static inline char *csprintf(char *buffer, char const *format, ...)
{
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(buffer, sizeof(temporary), format, arguments);
	va_end(arguments);
	return buffer;
}
#endif
"""

MAIN = r"""
#define EXPECT(condition, ...) do { if (!(condition)) { printf("FAIL " #condition ": " __VA_ARGS__); return 1; } } while (0)

/* a message in a block of exactly its own size, so that a write past it is seen */
struct guarded { byte *bytes; long size; };
static struct guarded guarded_new(long size)
{
	struct guarded block = { malloc((size_t)size), size };

	memset(block.bytes, 0xA5, (size_t)size);
	return block;
}

/* puts a different value in every byte the fields send, and the largest count in every array */
static long fill(struct data_packet_field *fields, byte *bytes, long *count)
{
	struct data_packet_field *field;
	byte *at = bytes;

	for (field = fields; field->type != _data_packet_field_end; field++)
	{
		if (field->type == _data_packet_field_array)
		{
			long element, inner = 0;

			memcpy(at, &field->count, sizeof(short));
			at += sizeof(short);
			for (element = 0; element < field->count; element++)
				at += fill(field + 1, at, &inner);
			field += inner;
			continue;
		}
		if (field->type != _data_packet_field_pad)
			for (long index = 0; index < field->size; index++)
				at[index] = (byte)((at - bytes + index) * 37 + (long)(field - fields) + 1);
		at += field->size;
	}
	*count = (long)(field - fields) + 1;
	return (long)(at - bytes);
}

static int messages(void)
{
	struct data_packet_group_definition *group = &data_0030aa68.group;
	short type;

	initialize_network_game_packets();
	EXPECT(group->packet_type_count == NUMBEROF(data_0030aa68.packets), "%d", group->packet_type_count);
	for (type = 0; type < group->packet_type_count; type++)
	{
		struct data_packet_entry *entry = &group->packets[type];
		struct data_packet_definition *definition = entry->definition;
		struct guarded sent = guarded_new(definition->size), got = guarded_new(definition->size);
		byte *encoded = malloc((size_t)group->maximum_encoded_packet_size);
		short size = (short)group->maximum_encoded_packet_size, full, length, got_type = 0, version = 1;
		long fields;

		data_packet_verify(definition);
		memset(sent.bytes, 0, (size_t)sent.size);
		memset(got.bytes, 0, (size_t)got.size);
		EXPECT(fill(definition->fields, sent.bytes, &fields) == definition->size, "%s", definition->name);
		EXPECT(encode_network_game_message(sent.bytes, encoded, &size, (enum network_game_message_type)type, 1), "%s",
			definition->name);
		full = size;
		EXPECT(full > 0 && full <= group->maximum_encoded_packet_size, "%s %d", definition->name, full);
		EXPECT(decode_network_game_message(got.bytes, encoded, &size, &got_type, &version, entry->packet_class),
			"%s: %s", definition->name, data_packet_groups_get_error());
		EXPECT(got_type == type && version == definition->version, "%s %d %d", definition->name, got_type, version);
		EXPECT(!memcmp(got.bytes, sent.bytes, (size_t)sent.size), "%s changed on the way", definition->name);

		/* another class's message is refused */
		size = full, got_type = 0, version = 1;
		EXPECT(!decode_network_game_message(got.bytes, encoded, &size, &got_type, &version,
			(entry->packet_class + 1) % group->packet_class_count), "%s taken as another class", definition->name);

		/* the header with any part of the message missing is refused: each length for the short ones, a sample of
		the long ones. The bytes are in a block of their own length, so that a read past them is seen. */
		for (length = 1; length < full; length = (short)(length + (length < 64 ? 1 : full / 40 + 1)))
		{
			byte *cut = malloc((size_t)length);

			memcpy(cut, encoded, (size_t)length);
			cut[length - 1] = encoded[full - 1];
			size = length, got_type = 0, version = 1;
			EXPECT(!decode_network_game_message(got.bytes, cut, &size, &got_type, &version, entry->packet_class),
				"%s taken at %d of %d bytes", definition->name, length, full);
			free(cut);
		}
		free(encoded);
		free(sent.bytes);
		free(got.bytes);
	}
	return 0;
}

/* every value of the header byte, on messages of every short length: nothing halts or reads outside the message */
static int headers(void)
{
	struct data_packet_group_definition *group = &data_0030aa68.group;
	long header, length;

	initialize_network_game_packets();
	for (header = 0; header < 256; header++)
		for (length = 1; length <= 40; length++)
		{
			struct guarded got = guarded_new(group->maximum_decoded_packet_size);
			byte *encoded = malloc((size_t)length);
			short size = (short)length, type = 0, version = 1;

			memset(encoded, 0xFF, (size_t)length);
			encoded[length - 1] = (byte)header;
			/* (as the class the header's own message is, so that the message is looked at) */
			if (decode_network_game_message(got.bytes, encoded, &size, &type, &version,
				header < group->packet_type_count ? group->packets[header].packet_class : 0))
				EXPECT(type == header, "type %d of header %d", type, header);
			free(encoded);
			free(got.bytes);
		}
	return 0;
}

/* the field kinds no message of the table uses, which other packets of the game do */
struct pair { short first; byte second[2]; };
struct mixed
{
	byte bytes[4]; short shorts[2]; long longs[2]; char string[8];
	short data_size; byte data[6]; short pair_count; struct pair pairs[3]; short unused;
};
static struct data_packet_field mixed_fields[] =
{
	{ _data_packet_field_bytes, 4 }, { _data_packet_field_shorts, 2 }, { _data_packet_field_longs, 2 },
	{ _data_packet_field_string, 7 }, { _data_packet_field_data, 6 },
	{ _data_packet_field_array, 3 },
		{ _data_packet_field_shorts, 1 }, { _data_packet_field_bytes, 2 }, { _data_packet_field_end },
	{ _data_packet_field_pad, 2 }, { _data_packet_field_end },
};
static struct data_packet_definition mixed_definition = { "mixed", 0, sizeof(struct mixed), 2, mixed_fields, FALSE };
enum { MIXED_STRING = 1 + 4 + 4 + 8, MIXED_DATA = MIXED_STRING + 4, MIXED_PAIRS = MIXED_DATA + 1 + 6 };

static boolean decode_mixed(byte const *encoded, long length, struct mixed **out)
{
	byte *exact = malloc((size_t)length);
	short version = 0, decoded_size = 0;
	boolean result;

	*out = calloc(1, sizeof(**out));
	memcpy(exact, encoded, (size_t)length);
	result = data_packet_decode(&mixed_definition, exact, (short)length, *out, &version, &decoded_size);
	free(exact);
	return result && version == 2;
}

static int mixed(void)
{
	struct mixed sent = { { 1, 2, 3, 4 }, { -2, 300 }, { -70000, 5 }, "abc", 6, { 9, 8, 7, 6, 5, 4 }, 2, { { 11, { 1, 2 } }, { -12, { 3, 4 } } } };
	struct mixed *got;
	byte encoded[128], changed[128];
	short size = 0;
	long length;

	data_packet_verify(&mixed_definition);
	EXPECT(data_packet_encode(&mixed_definition, NONE, &sent, encoded, &size, sizeof(encoded)), "encode");
	EXPECT(size == MIXED_PAIRS + 1 + 2 * 4 && encoded[0] == 2, "%d", size);
	EXPECT(decode_mixed(encoded, size, &got), "decode");
	EXPECT(!memcmp(&sent, got, sizeof(sent)), "round trip");
	free(got);
	/* what the fields cannot hold is not sent */
	sent.data_size = 7;
	EXPECT(!data_packet_encode(&mixed_definition, NONE, &sent, changed, &size, sizeof(changed)), "7 bytes of 6 sent");
	sent.data_size = 6, sent.pair_count = 4;
	EXPECT(!data_packet_encode(&mixed_definition, NONE, &sent, changed, &size, sizeof(changed)), "4 pairs of 3 sent");
	size = MIXED_PAIRS + 1 + 2 * 4;
	for (length = 1; length < size; length++)
	{
		EXPECT(!decode_mixed(encoded, length, &got), "taken at %d of %d bytes", length, size);
		free(got);
	}
	/* a data size or an element count over the field's own */
	for (length = 0; length < 2; length++)
	{
		long at = length ? MIXED_PAIRS : MIXED_DATA, limit = length ? 3 : 6, value;

		for (value = limit + 1; value < 256; value++)
		{
			memset(changed, 1, sizeof(changed));
			memcpy(changed, encoded, (size_t)size);
			changed[at] = (byte)value;
			EXPECT(!decode_mixed(changed, sizeof(changed), &got), "%d taken at %d", value, at);
			free(got);
		}
	}
	/* a string with no end inside its field */
	memset(changed, 'x', sizeof(changed));
	memcpy(changed, encoded, MIXED_STRING);
	EXPECT(!decode_mixed(changed, sizeof(changed), &got), "endless string taken");
	free(got);
	return 0;
}

int main(int argc, char **argv)
{
	int failed = argc != 2 ? 2 : !strcmp(argv[1], "messages") ? messages() : !strcmp(argv[1], "headers") ? headers() : mixed();

	if (!failed)
		printf("ok\n");
	return failed;
}
"""


def build(folder, changes=()):
    """The probe in `folder`; `changes` are (file, before, after), a fault put in that file."""
    text = {f"source/memory/{name}.c": (ROOT / f"source/memory/{name}.c").read_text(encoding="latin-1") for name in CODEC}
    text[MESSAGES] = (ROOT / MESSAGES).read_text(encoding="latin-1")
    for path, before, after in changes:
        text[path] = probe_source.mutated(text[path], before, after)
    (folder / "cseries").mkdir()
    for name in ("cseries.h", "cseries/cseries.h"):
        (folder / name).write_text(CSERIES)
    parts = ['#include "cseries.h"']
    for name in CODEC:
        (folder / f"{name}.c").write_text(text[f"source/memory/{name}.c"], encoding="latin-1")
        parts.append(f'#include "{name}.c"')
    # (by its own path: beside it is the port's stdio.h, which is not this program's)
    parts.append(f'#include "{ROOT / "port/linux/include/halo_port_limits.h"}"')
    messages = text[MESSAGES]
    parts += ['#include "networking/network_messages.h"',
              "/* fake: the log */", "void network_event(char *format, ...) { (void)format; }",
              probe_source.span_in(messages, "DATA_PACKET_FIELD", "initialize_network_game_packets", MESSAGES)]
    parts += [probe_source.function_in(messages, name) for name in (
        "encode_network_game_message", "decode_network_game_message")]
    source = folder / "probe.c"
    source.write_text("\n".join([*parts, MAIN]), encoding="latin-1")
    # (the codec swaps bytes in place at any address, which every processor the game runs on allows)
    return cc.build([source], output=folder / "probe", std="gnu11", sanitize=True, options=["-fms-extensions", "-fno-sanitize=alignment"],
                    includes=[folder, ROOT / "source/memory", ROOT / "source"],
                    relaxed=["unused-function", "unused-parameter", "unused-variable", "missing-field-initializers",
                             "missing-braces", "sign-compare", "format", "pointer-sign",
                             "constant-conversion", "char-subscripts", "int-to-pointer-cast", "pointer-to-int-cast"])


def run(probe, mode):
    result = subprocess.run([str(probe), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    return result.returncode, result.stdout + result.stderr


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("no C compiler")
    return build(tmp_path_factory.mktemp("packets"))


@pytest.mark.parametrize("mode", ["messages", "headers", "mixed"])
def test_packets(probe, mode):
    assert run(probe, mode) == (0, "ok\n")


def test_a_bound_left_out_fails(tmp_path):
    """The negative controls: a packet of the wrong class taken, and a count over its field's."""
    if not cc.available():
        pytest.skip("no C compiler")
    path = "source/memory/data_packet_groups.c"
    (tmp_path / "class").mkdir()
    probe = build(tmp_path / "class", [(path, "packet->packet_class == expected_packet_class", "1")])
    assert run(probe, "messages")[0] == 1
    path = "source/memory/data_packets.c"
    check = "if (data_size < 0 || data_size > field->count)"
    decode = probe_source.function_in((ROOT / path).read_text(encoding="latin-1"), "_data_packet_decode")
    unchecked = probe_source.mutated(decode, check, "if (data_size < 0)")
    (tmp_path / "count").mkdir()
    probe = build(tmp_path / "count", [(path, decode, unchecked)])
    assert run(probe, "mixed")[0] == 1
