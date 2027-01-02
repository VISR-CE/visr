/*
MAP_SHARE_FUZZ.C (test)

The frames a map download (port/linux/game/map_share.c) reads from the other
machines, right ones, changed ones and random ones in any order and cut
anywhere, with the address and undefined behavior sanitizers on: whatever
arrives, the download's own records still agree with each other after every
frame (the pieces asked for, the pieces had, who brings the pieces' hashes).
test_map_share_fuzz.py takes the constants and structures (config.inc) and
the code (under_test.inc).

usage: map_share_fuzz <seed> <downloads>
*/

#include "harness.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned short word;

#define csmemcmp(first, second, size) memcmp(first, second, size)
#define csmemcpy(destination, source, size) memcpy(destination, source, size)
#define csmemset(destination, value, size) memset(destination, value, size)
#define csmemmove(destination, source, size) memmove(destination, source, size)
#define _error_silent 0
#define error(level, ...) ((void)0)
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define CHECK_FAILED 1
#define _transport_result_operation_would_block (-2)
#define _transport_error_none 0
#ifndef MIN
#define MIN(first, second) ((first) < (second) ? (first) : (second))
#endif

#include "config.inc"

enum
{
	FAKE_FILES = 2,
	FRAMES_PER_DOWNLOAD = 600,
	/* (the bytes not read yet: room for all a machine was asked for at
	once, of which the frames of the fuzz take a part) */
	PENDING_BYTES = 0x100000,
	FUZZ_PENDING_BYTES = 0x10000,
	HONEST_UPDATES = 1000,
};

/* the fake world: a clock, the bytes the other end sent that were not read
yet, and a download of two files whose right bytes are known */
static unsigned long fake_now = 1000;
static unsigned long fake_random_state = 1;
static byte fake_pending[PENDING_BYTES];
static long fake_pending_size;
static long fake_pending_read;
/* (one frame in this many is a random one: few in most downloads, so that
they get to their end, and many in the others) */
static long fake_noise = 400;
/* (a read gives all there is room for, not a part of it) */
static boolean fake_whole_reads;
static boolean fake_ended;
static const unsigned long fake_sizes[FAKE_FILES] = {2 * MAP_SHARE_PIECE_BYTES + 1000, 700};
static struct map_share_file fake_catalog_file;
static int fake_endpoint_storage;
/* the addresses of the machines that wait at the listener, the next first */
static unsigned long fake_arrivals[4];
static short fake_arrival_count;
static short fake_arrival_next;

/* (as much of the real one as the code under test reads) */
struct transport_address
{
	struct
	{
		unsigned long long_words[4];
	} address;
};

static struct map_share_globals map_share_globals;

static unsigned long fake_random(void)
{
	fake_random_state ^= fake_random_state << 13;
	fake_random_state &= 0xFFFFFFFFul;
	fake_random_state ^= fake_random_state >> 17;
	fake_random_state ^= fake_random_state << 5;
	fake_random_state &= 0xFFFFFFFFul;
	return fake_random_state;
}

static long fake_below(long limit)
{
	return (long)(fake_random() % (unsigned long)limit);
}

static byte fake_byte_of(short file, unsigned long position)
{
	return (byte)(position * 31 + (position >> 8) * 7 + (unsigned long)file * 13 + 5);
}

static unsigned long system_milliseconds(void)
{
	return fake_now;
}

/* (not BLAKE2b: any hash does, the code under test only compares them) */
static void p2p_blake2b_256(void const *data, unsigned long size, byte *hash)
{
	unsigned long sums[4] = {2166136261ul, 40503ul, 7ul, size};
	unsigned long index;
	short part;

	for (index = 0; index < size; index++)
	{
		sums[index & 3] = (sums[index & 3] ^ ((byte const *)data)[index]) * 16777619ul;
		sums[(index + 1) & 3] += sums[index & 3] >> 7;
	}
	for (index = 0; index < MAP_SHARE_HASH_BYTES; index++)
	{
		part = (short)(index & 3);
		sums[part] = sums[part] * 1103515245ul + 12345ul + sums[(part + 1) & 3];
		hash[index] = (byte)(sums[part] >> 16);
	}
}

static void map_share_file_hash_of_pieces(unsigned long size, byte const *piece_hashes, long piece_count, byte *hash)
{
	(void)size;
	p2p_blake2b_256(piece_hashes, (unsigned long)piece_count * MAP_SHARE_HASH_BYTES, hash);
}

static void fake_piece_hash(short file, long piece, byte *hash)
{
	unsigned long start = (unsigned long)piece * MAP_SHARE_PIECE_BYTES;
	unsigned long bytes = MIN(MAP_SHARE_PIECE_BYTES, fake_sizes[file] - start);
	byte *data = malloc(bytes);
	unsigned long index;

	for (index = 0; index < bytes; index++)
		data[index] = fake_byte_of(file, start + index);
	p2p_blake2b_256(data, bytes, hash);
	free(data);
}

/* the game around map_share.c */
static struct map_share_file *map_share_file_get(short index)
{
	return index == 0 ? &fake_catalog_file : NULL;
}

static boolean map_share_file_unchanged(struct map_share_file const *file)
{
	(void)file;
	return TRUE;
}

static boolean map_share_sending(void)
{
	return TRUE;
}

static void current_files_update(boolean hash)
{
	(void)hash;
}

static boolean current_files_hashed(void)
{
	return TRUE;
}

/* (whether a file had may be sent on is map_share_files.c's to say) */
static boolean download_file_sendable(struct download_file *file)
{
	return file->kind == 0;
}

/* (the part file is open from the start here) */
static boolean download_file_open(struct download_file *file, short index)
{
	(void)index;
	file->state = _file_transferring;
	return TRUE;
}

static void delete_transport_endpoint(struct transport_endpoint *endpoint)
{
	(void)endpoint;
}

static boolean endpoint_readable(struct transport_endpoint *endpoint, long milliseconds)
{
	(void)endpoint;
	(void)milliseconds;
	return fake_arrival_next < fake_arrival_count;
}

static struct transport_endpoint *accept_endpoint(struct transport_endpoint *listener)
{
	(void)listener;
	return (struct transport_endpoint *)&fake_endpoint_storage;
}

static short set_endpoint_blocking(struct transport_endpoint *endpoint, boolean blocking)
{
	(void)endpoint;
	(void)blocking;
	return _transport_error_none;
}

static short get_endpoint_address(struct transport_endpoint *endpoint, struct transport_address *address)
{
	(void)endpoint;
	address->address.long_words[0] = fake_arrivals[fake_arrival_next++];
	return _transport_error_none;
}

/* (a machine that joined: the host's list of machines is not asked) */
static boolean map_share_host(void)
{
	return FALSE;
}

static boolean host_machine_address(unsigned long address)
{
	(void)address;
	return TRUE;
}

static short read_endpoint(struct transport_endpoint *endpoint, void *buffer, short size)
{
	long bytes = fake_pending_size - fake_pending_read;
	long part;

	(void)endpoint;
	if (bytes <= 0)
		return _transport_result_operation_would_block;
	/* (in the parts a connection gives them in) */
	part = fake_whole_reads ? bytes : 1 + fake_below(fake_below(4) ? 0x4000 : 9);
	bytes = MIN(MIN(bytes, (long)size), part);
	memcpy(buffer, fake_pending + fake_pending_read, (size_t)bytes);
	fake_pending_read += bytes;
	return (short)bytes;
}

/* (the sending side: what each of two connections wrote, kept until the
checks have read it, and how its socket takes the bytes) */
enum
{
	FAKE_SENDERS = 2,
	FAKE_SENT_BYTES = 0x100000
};

static int fake_send_endpoints[FAKE_SENDERS];
static byte fake_sent[FAKE_SENDERS][FAKE_SENT_BYTES];
static long fake_sent_size[FAKE_SENDERS];
static boolean fake_send_blocked[FAKE_SENDERS];
static boolean fake_send_stutters;
static long fake_upload_limit = 0x100000;
static boolean fake_connect_decided;
static boolean fake_connect_made;

static long write_endpoint(struct transport_endpoint *endpoint, void const *buffer, long size)
{
	short index;
	long taken = size;

	for (index = 0; index < FAKE_SENDERS; index++)
	{
		if (endpoint == (struct transport_endpoint *)&fake_send_endpoints[index])
			break;
	}
	if (index == FAKE_SENDERS)
		return size;
	if (fake_send_blocked[index])
		return _transport_result_operation_would_block;
	if (fake_send_stutters)
	{
		long roll = fake_below(4);

		if (roll == 0)
			return _transport_result_operation_would_block;
		if (roll == 1)
			taken = 1 + fake_below(size);
	}
	if (taken > FAKE_SENT_BYTES - fake_sent_size[index])
	{
		printf("a connection wrote more than the checks keep\n");
		exit(CHECK_FAILED);
	}
	memcpy(fake_sent[index] + fake_sent_size[index], buffer, (size_t)taken);
	fake_sent_size[index] += taken;
	return taken;
}

static long upload_limit(void)
{
	return fake_upload_limit;
}

struct connection;

static boolean connection_connected(struct connection *connection, boolean *connected)
{
	(void)connection;
	*connected = fake_connect_made;
	return fake_connect_decided;
}

static void connection_close(struct connection *connection, char const *reason);

/* (the real ones end the download: its connections go, which the code that
was reading one of them has to bear) */
static void fake_end(void)
{
	short index;

	fake_ended = TRUE;
	for (index = 0; index < MAXIMUM_CONNECTIONS; index++)
	{
		if (map_share_globals.connections[index].used)
			connection_close(&map_share_globals.connections[index], "the download ended");
	}
}

static void download_fail(char const *reason)
{
	(void)reason;
	fake_end();
}

static void download_finish(void)
{
	fake_end();
}

#include "under_test.inc"

static void fake_download_begin(void)
{
	struct download *download = &map_share_globals.download;
	short index;
	long piece;

	memset(&map_share_globals, 0, sizeof(map_share_globals));
	fake_ended = FALSE;
	fake_pending_size = fake_pending_read = 0;
	download->state = _download_transferring;
	download->in_progress = TRUE;
	download->file_count = FAKE_FILES;
	download->source_count = 2;
	for (index = 0; index < MAXIMUM_FILES; index++)
		map_share_globals.current_files[index] = NONE;
	for (index = 0; index < FAKE_FILES; index++)
	{
		struct download_file *file = &download->files[index];
		byte *hashes;

		file->kind = index;
		file->size = fake_sizes[index];
		file->piece_count = (long)((file->size + MAP_SHARE_PIECE_BYTES - 1) / MAP_SHARE_PIECE_BYTES);
		hashes = calloc((size_t)file->piece_count, MAP_SHARE_HASH_BYTES);
		for (piece = 0; piece < file->piece_count; piece++)
			fake_piece_hash(index, piece, hashes + piece * MAP_SHARE_HASH_BYTES);
		map_share_file_hash_of_pieces(file->size, hashes, file->piece_count, file->hash);
		file->have = calloc((size_t)(file->piece_count + 7) / 8, 1);
		file->asked = calloc((size_t)file->piece_count, 1);
		file->hashes_connection = NONE;
		file->stream = tmpfile();
		file->sendable = _sendable_unknown;
		if (fake_below(2))
		{
			file->state = _file_transferring;
			file->piece_hashes = hashes;
		}
		else
		{
			file->state = _file_awaiting_hashes;
			file->hashes_coming = hashes;
			memset(hashes, 0, (size_t)file->piece_count * MAP_SHARE_HASH_BYTES);
		}
		download->total_bytes += file->size;
	}
	/* (and this machine sends a file of its own, the first's or another) */
	memset(&fake_catalog_file, 0, sizeof(fake_catalog_file));
	fake_catalog_file.used = fake_catalog_file.ready = TRUE;
	fake_catalog_file.size = fake_sizes[1];
	fake_catalog_file.piece_count = 1;
	memcpy(fake_catalog_file.hash, download->files[fake_below(2)].hash, MAP_SHARE_HASH_BYTES);
	fake_catalog_file.hash[0] ^= (byte)fake_below(2);
	map_share_globals.current_files[0] = 0;
}

static void fake_download_end(void)
{
	struct download *download = &map_share_globals.download;
	short index;

	for (index = 0; index < MAXIMUM_CONNECTIONS; index++)
	{
		if (map_share_globals.connections[index].used)
			connection_free(&map_share_globals.connections[index]);
	}
	for (index = 0; index < FAKE_FILES; index++)
	{
		struct download_file *file = &download->files[index];

		free(file->piece_hashes);
		free(file->hashes_coming);
		free(file->have);
		free(file->asked);
		if (file->stream)
			fclose(file->stream);
	}
}

static struct connection *fake_connection_new(short index)
{
	struct download *download = &map_share_globals.download;
	struct connection *connection = &map_share_globals.connections[index];
	short file;

	memset(connection, 0, sizeof(*connection));
	connection->used = TRUE;
	connection->state = _connection_open;
	connection->outgoing = fake_below(2) != 0;
	connection->source = connection->outgoing ? (short)fake_below(2) : NONE;
	connection->address = 0x0A000001ul + (unsigned long)index;
	connection->endpoint = (struct transport_endpoint *)&fake_endpoint_storage;
	connection->input = malloc(INPUT_BYTES);
	connection->output = malloc(OUTPUT_BYTES);
	for (file = 0; file < MAXIMUM_FILES; file++)
		connection->download_file[file] = connection->catalog_file[file] = NONE;
	if (connection->outgoing)
	{
		connection->file_count = FAKE_FILES;
		for (file = 0; file < FAKE_FILES; file++)
			memcpy(connection->file_hashes[file], download->files[file].hash, MAP_SHARE_HASH_BYTES);
	}
	return connection;
}

static void fake_frame(byte type, byte const *body, long size)
{
	byte *frame = fake_pending + fake_pending_size;

	if (fake_pending_size + 5 + size > PENDING_BYTES)
		return;
	put_long(frame, (unsigned long)(size + 1));
	frame[4] = type;
	memcpy(frame + 5, body, (size_t)size);
	fake_pending_size += 5 + size;
}

static byte fake_body[0x8000];

/* the frame a right machine would send now, if there is one: its hello, the
next block of a piece asked of it, the pieces' hashes asked of it; now and
then with a byte changed */
static short fake_unheard_file(struct connection *connection)
{
	short file;

	for (file = 0; file < connection->file_count; file++)
	{
		if (!connection->state_heard[file])
			return file;
	}
	return NONE;
}

static boolean fake_right_frame(struct connection *connection)
{
	struct download *download = &map_share_globals.download;
	short connection_index = (short)(connection - map_share_globals.connections);
	short file;
	long size = 0;
	byte type = 0;

	if (!connection->hello_heard)
	{
		type = _frame_hello;
		put_long(fake_body, FRAME_MAGIC);
		fake_body[4] = FRAME_VERSION;
		fake_body[5] = FAKE_FILES;
		for (file = 0; file < FAKE_FILES; file++)
			memcpy(fake_body + 6 + file * MAP_SHARE_HASH_BYTES, download->files[file].hash, MAP_SHARE_HASH_BYTES);
		size = 6 + FAKE_FILES * MAP_SHARE_HASH_BYTES;
	}
	else if (fake_unheard_file(connection) != NONE)
	{
		/* (what it has: all of it mostly, so that it is asked for pieces) */
		type = _frame_state;
		fake_body[0] = (byte)fake_unheard_file(connection);
		fake_body[1] = fake_below(5) ? _have_all : (byte)fake_below(4);
		size = 2;
	}
	else if (connection->request_count && fake_below(8))
	{
		struct request *request = &connection->requests[fake_below(5) ? 0 : fake_below(connection->request_count)];
		unsigned long start = (unsigned long)request->piece * MAP_SHARE_PIECE_BYTES;
		unsigned long piece_bytes = MIN(MAP_SHARE_PIECE_BYTES, fake_sizes[request->file] - start);
		unsigned long most = (unsigned long)(fake_below(6) ? 0x3000 + fake_below(0x2F00) : 1 + fake_below(0x400));
		unsigned long bytes = MIN(piece_bytes - request->received, most);
		unsigned long index;

		/* (now and then more than the piece has left) */
		if (!fake_below(25))
			bytes = MIN(bytes, 0x4000) + 1 + (unsigned long)fake_below(0x800);
		type = _frame_block;
		for (file = 0; file < connection->file_count; file++)
		{
			if (connection->download_file[file] == request->file)
				fake_body[0] = (byte)file;
		}
		put_long(fake_body + 1, (unsigned long)request->piece);
		put_long(fake_body + 5, request->received);
		for (index = 0; index < bytes; index++)
			fake_body[9 + index] = fake_byte_of(request->file, start + request->received + index);
		size = 9 + (long)bytes;
	}
	else
	{
		for (file = 0; file < connection->file_count; file++)
		{
			struct download_file *wanted =
				connection->download_file[file] == NONE ? NULL : &download->files[connection->download_file[file]];
			long count;
			long piece;

			if (!wanted || !wanted->hashes_coming)
				continue;
			/* (the code that asks for them is not under test: asked of this one) */
			if (wanted->hashes_connection == NONE)
				wanted->hashes_connection = connection_index;
			if (wanted->hashes_connection != connection_index)
				continue;
			count = 1 + fake_below(wanted->piece_count - wanted->hashes_received);
			type = _frame_hashes;
			fake_body[0] = (byte)file;
			put_long(fake_body + 1, (unsigned long)wanted->hashes_received);
			fake_body[5] = (byte)count;
			fake_body[6] = (byte)(count >> 8);
			for (piece = 0; piece < count; piece++)
			{
				fake_piece_hash(connection->download_file[file], wanted->hashes_received + piece,
					fake_body + 7 + piece * MAP_SHARE_HASH_BYTES);
			}
			/* (now and then more of them than the file has pieces) */
			if (!fake_below(12))
			{
				long more = 1 + fake_below(40);

				for (piece = count * MAP_SHARE_HASH_BYTES; piece < (count + more) * MAP_SHARE_HASH_BYTES; piece++)
					fake_body[7 + piece] = (byte)fake_below(256);
				count += more;
				fake_body[5] = (byte)count;
				fake_body[6] = (byte)(count >> 8);
			}
			size = 7 + count * MAP_SHARE_HASH_BYTES;
			break;
		}
	}
	if (!type)
		return FALSE;
	if (!fake_below(150))
		fake_body[fake_below(size)] ^= (byte)(1 << fake_below(8));
	if (!fake_below(300))
		size = fake_below(size + 1);
	fake_frame(type, fake_body, size);
	return TRUE;
}

/* any frame: a kind there is or is not, a body of small numbers (files,
pieces, places and counts there may be) or of anything */
static void fake_any_frame(void)
{
	static const unsigned long numbers[] = {0, 1, 2, 3, 4, 0xFF, 0x100, 0x3FFFF, 0x40000, 0x7FFFFFFF, 0x80000000,
		0xFFFFFFFF};
	long size = fake_below(8) ? fake_below(48) : fake_below(0x6100);
	long index;

	for (index = 0; index < size; index++)
		fake_body[index] = (byte)fake_random();
	if (fake_below(4))
	{
		fake_body[0] = (byte)fake_below(3);
		for (index = 1; index + 4 <= size && index < 20; index += 4)
			put_long(fake_body + index, numbers[fake_below((long)(sizeof(numbers) / sizeof(numbers[0])))]);
		if (fake_below(2) && size > 5)
			fake_body[5] = (byte)fake_below(4);
	}
	if (fake_below(30))
		fake_frame((byte)fake_below(11), fake_body, size);
	else
	{
		/* (a length that is not a frame's) */
		put_long(fake_pending + fake_pending_size, fake_below(2) ? 0 : fake_random());
		fake_pending_size += 4;
	}
}

static void fake_check(boolean condition, char const *what, unsigned long seed, long download, long frame)
{
	if (!condition)
	{
		printf("%s (seed %lu, download %ld, frame %ld)\n", what, seed, download, frame);
		exit(CHECK_FAILED);
	}
}

/* what must hold whatever arrived */
static void fake_checks(unsigned long seed, long download_number, long frame)
{
	struct download *download = &map_share_globals.download;
	short index;
	short file_index;
	long piece;

	for (file_index = 0; file_index < FAKE_FILES; file_index++)
	{
		struct download_file *file = &download->files[file_index];
		long have = 0;

		for (piece = 0; piece < file->piece_count; piece++)
		{
			short asked = 0;
			short request;

			for (index = 0; index < MAXIMUM_CONNECTIONS; index++)
			{
				struct connection *connection = &map_share_globals.connections[index];

				for (request = 0; connection->used && request < connection->request_count; request++)
					asked += connection->requests[request].file == file_index && connection->requests[request].piece == piece;
			}
			fake_check(file->asked[piece] == asked, "a piece's count of requests is not its requests", seed,
				download_number, frame);
			have += (file->have[piece >> 3] >> (piece & 7)) & 1;
		}
		fake_check(have == file->have_count, "the count of pieces had is not the pieces had", seed, download_number,
			frame);
		fake_check(file->hashes_received >= 0 && file->hashes_received <= file->piece_count,
			"more hashes than pieces", seed, download_number, frame);
		fake_check(file->hashes_connection == NONE || (file->hashes_connection >= 0 &&
			file->hashes_connection < MAXIMUM_CONNECTIONS &&
			map_share_globals.connections[file->hashes_connection].used),
			"hashes awaited of a connection that is gone", seed, download_number, frame);
		fake_check(!file->piece_hashes || !file->hashes_coming, "hashes both had and coming", seed, download_number,
			frame);
	}
	for (index = 0; index < MAXIMUM_CONNECTIONS; index++)
	{
		struct connection *connection = &map_share_globals.connections[index];
		short request;

		if (!connection->used)
			continue;
		fake_check(connection->input_size >= 0 && connection->input_size <= INPUT_BYTES &&
			connection->output_size >= 0 && connection->output_size <= OUTPUT_BYTES, "a buffer past its end", seed,
			download_number, frame);
		fake_check(connection->request_count >= 0 && connection->request_count <= REQUESTS_PER_CONNECTION &&
			connection->serving_count >= 0 && connection->serving_count <= SERVING_PER_CONNECTION &&
			connection->file_count >= 0 && connection->file_count <= MAXIMUM_FILES, "a count past its limit", seed,
			download_number, frame);
		for (request = 0; request < connection->request_count; request++)
		{
			struct request *asked = &connection->requests[request];

			fake_check(asked->file >= 0 && asked->file < FAKE_FILES && asked->piece >= 0 &&
				asked->piece < download->files[asked->file].piece_count && asked->received <= MAP_SHARE_PIECE_BYTES,
				"a request of no piece", seed, download_number, frame);
		}
	}
}

/* what was read goes from the bytes not read yet */
static void fake_pending_compact(void)
{
	memmove(fake_pending, fake_pending + fake_pending_read, (size_t)(fake_pending_size - fake_pending_read));
	fake_pending_size -= fake_pending_read;
	fake_pending_read = 0;
}

/* a download whose files have their hashes, and one machine the host named */
static struct connection *fake_plain_download_begin(void)
{
	struct download *download = &map_share_globals.download;
	struct connection *connection;
	short index;
	long piece;

	fake_download_begin();
	for (index = 0; index < FAKE_FILES; index++)
	{
		struct download_file *file = &download->files[index];

		if (file->state == _file_transferring)
			continue;
		for (piece = 0; piece < file->piece_count; piece++)
			fake_piece_hash(index, piece, file->hashes_coming + piece * MAP_SHARE_HASH_BYTES);
		file->piece_hashes = file->hashes_coming;
		file->hashes_coming = NULL;
		file->state = _file_transferring;
	}
	connection = fake_connection_new(0);
	if (!connection->outgoing)
	{
		connection->outgoing = TRUE;
		connection->file_count = FAKE_FILES;
		for (index = 0; index < FAKE_FILES; index++)
			memcpy(connection->file_hashes[index], download->files[index].hash, MAP_SHARE_HASH_BYTES);
	}
	connection->source = 0;
	return connection;
}

static void fake_hello_and_states(void)
{
	struct download *download = &map_share_globals.download;
	short file;

	put_long(fake_body, FRAME_MAGIC);
	fake_body[4] = FRAME_VERSION;
	fake_body[5] = FAKE_FILES;
	for (file = 0; file < FAKE_FILES; file++)
		memcpy(fake_body + 6 + file * MAP_SHARE_HASH_BYTES, download->files[file].hash, MAP_SHARE_HASH_BYTES);
	fake_frame(_frame_hello, fake_body, 6 + FAKE_FILES * MAP_SHARE_HASH_BYTES);
	for (file = 0; file < FAKE_FILES; file++)
	{
		fake_body[0] = (byte)file;
		fake_body[1] = _have_all;
		fake_frame(_frame_state, fake_body, 2);
	}
}

/* the blocks of the piece `request` asks for, whole: the map's own bytes, or
with `wrong` bytes that are not the map's */
static void fake_piece_frames(struct connection *connection, struct request const *request, boolean wrong)
{
	unsigned long start = (unsigned long)request->piece * MAP_SHARE_PIECE_BYTES;
	unsigned long piece_bytes = MIN(MAP_SHARE_PIECE_BYTES, fake_sizes[request->file] - start);
	unsigned long offset;
	short file;

	for (offset = 0; offset < piece_bytes; offset += MAP_SHARE_BLOCK_BYTES)
	{
		unsigned long bytes = MIN(MAP_SHARE_BLOCK_BYTES, piece_bytes - offset);
		unsigned long position;

		for (file = 0; file < connection->file_count; file++)
		{
			if (connection->download_file[file] == request->file)
				fake_body[0] = (byte)file;
		}
		put_long(fake_body + 1, (unsigned long)request->piece);
		put_long(fake_body + 5, offset);
		for (position = 0; position < bytes; position++)
			fake_body[9 + position] = (byte)(fake_byte_of(request->file, start + offset + position) ^ (wrong ? 0x55 : 0));
		fake_frame(_frame_block, fake_body, 9 + (long)bytes);
	}
}

/* a machine that answers at once and in full: each piece asked of it, whole,
before the next update. The updates the download takes, which a limit on the
frames of one update must not add to; NONE if it does not end */
static long fake_honest_download(void)
{
	struct download *download = &map_share_globals.download;
	struct connection *connection = fake_plain_download_begin();
	boolean answered[FAKE_FILES][8];
	long updates;
	short index;

	memset(answered, 0, sizeof(answered));
	fake_whole_reads = TRUE;
	fake_hello_and_states();
	for (updates = 1; updates <= HONEST_UPDATES && connection->used && !fake_ended; updates++)
	{
		fake_pending_compact();
		for (index = 0; index < connection->request_count; index++)
		{
			struct request *request = &connection->requests[index];

			if (answered[request->file][request->piece])
				continue;
			answered[request->file][request->piece] = TRUE;
			fake_piece_frames(connection, request, FALSE);
		}
		connection_read(connection);
		if (!connection->used)
			break;
		connection->output_size = 0;
		connection_ask(connection);
		if (download->files[0].have_count == download->files[0].piece_count &&
			download->files[1].have_count == download->files[1].piece_count)
		{
			download_finish();
		}
	}
	fake_whole_reads = FALSE;
	if (!fake_ended)
		updates = NONE;
	fake_download_end();
	return updates;
}

/* a machine that never stops: small frames, more of them than one update
handles. The most frames one update handled, and whether the rest were all
handled by later ones, none lost */
static long fake_flood(boolean *whole)
{
	struct connection *connection = fake_plain_download_begin();
	long frames = 4 * INPUT_BYTES / 5;
	long most = 0;
	long handled = 0;
	long updates;
	long index;

	fake_whole_reads = TRUE;
	fake_hello_and_states();
	connection_read(connection);
	for (index = 0; index < frames; index++)
		fake_frame(_frame_keep_alive, fake_body, 0);
	for (updates = 0; updates < frames && connection->used && handled < frames; updates++)
	{
		long before = fake_pending_size - fake_pending_read + connection->input_size;
		long now;

		connection_read(connection);
		now = (before - (fake_pending_size - fake_pending_read + connection->input_size)) / 5;
		handled += now;
		if (now > most)
			most = now;
	}
	*whole = connection->used && handled == frames && !connection->input_size;
	fake_whole_reads = FALSE;
	fake_download_end();
	return most;
}

/* a machine the host did not name connects, is asked for a piece and sends
bytes that are not the map's: whether its address is then let in again
(`refused_admitted`), and whether another address still is (`other_admitted`) */
static void fake_wrong_piece_then_accept(boolean *refused_admitted, boolean *other_admitted)
{
	struct map_share_globals *globals = &map_share_globals;
	struct connection *connection = fake_plain_download_begin();
	unsigned long refused = connection->address;
	unsigned long other = refused + 100;
	short index;

	*refused_admitted = *other_admitted = FALSE;
	connection->outgoing = FALSE;
	connection->source = NONE;
	fake_whole_reads = TRUE;
	fake_hello_and_states();
	connection_read(connection);
	connection->output_size = 0;
	connection_ask(connection);
	if (connection->used && connection->request_count > 0)
	{
		fake_pending_compact();
		fake_piece_frames(connection, &connection->requests[0], TRUE);
		for (index = 0; index < 64 && connection->used; index++)
			connection_read(connection);
	}
	if (!connection->used)
	{
		fake_arrivals[0] = refused;
		fake_arrivals[1] = other;
		fake_arrival_count = 2;
		fake_arrival_next = 0;
		globals->listener = (struct transport_endpoint *)&fake_endpoint_storage;
		connection_accept();
		globals->listener = NULL;
		fake_arrival_count = fake_arrival_next = 0;
		for (index = 0; index < MAXIMUM_CONNECTIONS; index++)
		{
			struct connection *accepted = &globals->connections[index];

			if (accepted->used && !accepted->outgoing)
			{
				*refused_admitted = *refused_admitted || accepted->address == refused;
				*other_admitted = *other_admitted || accepted->address == other;
			}
		}
	}
	fake_whole_reads = FALSE;
	fake_download_end();
}

/* a hello that lists one file twice: whether the second of them is matched to
the download's file as well */
static boolean fake_repeated_hello(void)
{
	struct download *download = &map_share_globals.download;
	struct connection *connection = fake_plain_download_begin();
	boolean matched;
	short file;

	connection->outgoing = FALSE;
	connection->source = NONE;
	connection->file_count = 0;
	fake_whole_reads = TRUE;
	put_long(fake_body, FRAME_MAGIC);
	fake_body[4] = FRAME_VERSION;
	fake_body[5] = FAKE_FILES;
	for (file = 0; file < FAKE_FILES; file++)
		memcpy(fake_body + 6 + file * MAP_SHARE_HASH_BYTES, download->files[0].hash, MAP_SHARE_HASH_BYTES);
	fake_frame(_frame_hello, fake_body, 6 + FAKE_FILES * MAP_SHARE_HASH_BYTES);
	connection_read(connection);
	matched = !connection->used || connection->download_file[0] != 0 || connection->download_file[1] != NONE;
	fake_whole_reads = FALSE;
	fake_download_end();
	return matched;
}

/* The sending side. Two connections ask for pieces at random (pieces had,
not had, past the file, of a file that is not sent, of a file whose bytes
cannot be read, and requests that are not requests), while their sockets
block and take part of what is written. A plain model says what each must
be serving; every frame written is read back against it. */
enum
{
	SERVING_ROUNDS = 600,
	DRAIN_ROUNDS = 400,
	UNREADABLE_FILE = 1
};

struct fake_served
{
	short file;
	long piece;
	unsigned long offset;
};

static struct fake_served fake_queue[FAKE_SENDERS][SERVING_PER_CONNECTION];
static short fake_queue_count[FAKE_SENDERS];
static long fake_parsed[FAKE_SENDERS];
static boolean fake_had[8];
static unsigned long fake_block_bytes;
static byte fake_stream[FAKE_SENT_BYTES + OUTPUT_BYTES];

static void fake_queue_pop(short index)
{
	fake_queue_count[index]--;
	memmove(&fake_queue[index][0], &fake_queue[index][1],
		(size_t)fake_queue_count[index] * sizeof(fake_queue[index][0]));
}

static boolean fake_model_sendable(short index, short file, long piece)
{
	if (file == 0)
		return piece >= 0 && piece < map_share_globals.download.files[0].piece_count && fake_had[piece];
	return index == 1 && file == UNREADABLE_FILE && piece >= 0 && piece < fake_catalog_file.piece_count;
}

/* (the frames a connection has made since the last look, written or still
waiting: after a request, at most the one refusal; after serving, blocks of
the piece at the head of its line, in order, or the refusal of a piece that
could not be read) */
static boolean fake_sent_frames(short index, boolean serving, short refused_file, long refused_piece, long *frames)
{
	struct connection *connection = &map_share_globals.connections[index];
	long total = fake_sent_size[index] + connection->output_size;
	long dropped;

	*frames = 0;
	if (connection->output_size < 0 || connection->output_size > OUTPUT_BYTES)
		return FALSE;
	memcpy(fake_stream, fake_sent[index], (size_t)fake_sent_size[index]);
	memcpy(fake_stream + fake_sent_size[index], connection->output, (size_t)connection->output_size);
	while (fake_parsed[index] < total)
	{
		byte const *frame = fake_stream + fake_parsed[index];
		long size;
		byte const *body = frame + 5;

		if (total - fake_parsed[index] < 5)
			return FALSE;
		size = (long)get_long(frame) - 1;
		if (size < 0 || size > total - fake_parsed[index] - 5)
			return FALSE;
		if (!serving)
		{
			if (frame[4] != _frame_refuse || size != 5 || body[0] != (byte)refused_file ||
				get_long(body + 1) != (unsigned long)refused_piece)
			{
				return FALSE;
			}
		}
		else
		{
			struct fake_served *head = &fake_queue[index][0];

			if (!fake_queue_count[index] || size < 5 || body[0] != (byte)head->file ||
				get_long(body + 1) != (unsigned long)head->piece)
			{
				return FALSE;
			}
			if (frame[4] == _frame_refuse)
			{
				if (size != 5 || head->file != UNREADABLE_FILE)
					return FALSE;
				fake_queue_pop(index);
			}
			else if (frame[4] == _frame_block)
			{
				unsigned long file_size = fake_sizes[0];
				unsigned long position = (unsigned long)head->piece * MAP_SHARE_PIECE_BYTES + head->offset;
				unsigned long bytes = MIN((unsigned long)MAP_SHARE_BLOCK_BYTES,
					MIN(file_size - position, MAP_SHARE_PIECE_BYTES - head->offset));
				unsigned long byte_index;

				if (head->file != 0 || (unsigned long)size != 9 + bytes || get_long(body + 5) != head->offset)
					return FALSE;
				for (byte_index = 0; byte_index < bytes; byte_index++)
				{
					if (body[9 + byte_index] != fake_byte_of(0, position + byte_index))
						return FALSE;
				}
				head->offset += bytes;
				fake_block_bytes += bytes;
				if (position + bytes >= file_size || head->offset >= MAP_SHARE_PIECE_BYTES)
					fake_queue_pop(index);
			}
			else
			{
				return FALSE;
			}
		}
		fake_parsed[index] += 5 + size;
		(*frames)++;
	}
	dropped = MIN(fake_parsed[index], fake_sent_size[index]);
	memmove(fake_sent[index], fake_sent[index] + dropped, (size_t)(fake_sent_size[index] - dropped));
	fake_sent_size[index] -= dropped;
	fake_parsed[index] -= dropped;
	return TRUE;
}

static boolean fake_serving_agrees(short index)
{
	struct connection *connection = &map_share_globals.connections[index];
	short entry;

	if (connection->serving_count != fake_queue_count[index])
		return FALSE;
	for (entry = 0; entry < fake_queue_count[index]; entry++)
	{
		if (connection->serving[entry].file != fake_queue[index][entry].file ||
			connection->serving[entry].piece != fake_queue[index][entry].piece ||
			connection->serving[entry].offset != fake_queue[index][entry].offset)
		{
			return FALSE;
		}
	}
	return TRUE;
}

static boolean fake_request_once(short index)
{
	struct connection *connection = &map_share_globals.connections[index];
	byte body[8];
	long size = fake_below(8) ? 5 : fake_below(8);
	short file = (short)(fake_below(8) ? fake_below(FAKE_FILES) : fake_below(256));
	long piece = fake_below(8) ? fake_below(5) - 1 : (long)(fake_below(0x7FFFFFFF) * 3);
	boolean room = frame_room(connection, 5);
	boolean refused = FALSE;
	long frames;

	memset(body, 0, sizeof(body));
	body[0] = (byte)file;
	put_long(body + 1, (unsigned long)piece);
	piece = (long)get_long(body + 1);
	frame_request(connection, body, size);
	if (size == 5 && file < FAKE_FILES)
	{
		if (fake_model_sendable(index, file, piece) && fake_queue_count[index] < SERVING_PER_CONNECTION)
		{
			struct fake_served *served = &fake_queue[index][fake_queue_count[index]++];

			served->file = file;
			served->piece = piece;
			served->offset = 0;
		}
		else
		{
			refused = TRUE;
		}
	}
	return fake_sent_frames(index, FALSE, file, piece, &frames) && frames == (refused && room ? 1 : 0) &&
		fake_serving_agrees(index);
}

static boolean fake_serve_once(unsigned long *allowed, unsigned long milliseconds)
{
	short index;
	long frames;

	fake_now += milliseconds;
	*allowed += MIN(milliseconds, 1000ul) * (unsigned long)fake_upload_limit / 1000;
	/* (as an update does: what waited for the socket goes first) */
	for (index = 0; index < FAKE_SENDERS; index++)
		connection_flush(&map_share_globals.connections[index]);
	serve_blocks();
	for (index = 0; index < FAKE_SENDERS; index++)
	{
		if (!fake_sent_frames(index, TRUE, NONE, NONE, &frames) || !fake_serving_agrees(index))
			return FALSE;
	}
	return fake_block_bytes <= *allowed;
}

static char const *fake_serving(void)
{
	struct map_share_globals *globals = &map_share_globals;
	struct download_file *file;
	unsigned long allowed = 0;
	unsigned long position;
	char const *failure = NULL;
	short index;
	long piece;
	long round;

	fake_plain_download_begin();
	file = &globals->download.files[0];
	for (position = 0; position < fake_sizes[0]; position++)
		fputc(fake_byte_of(0, position), file->stream);
	fflush(file->stream);
	for (piece = 0; piece < file->piece_count; piece++)
	{
		fake_had[piece] = fake_below(4) != 0;
		if (fake_had[piece])
			file->have[piece >> 3] |= (byte)(1 << (piece & 7));
	}
	for (index = 0; index < FAKE_SENDERS; index++)
	{
		struct connection *connection = index ? fake_connection_new(index) : &globals->connections[0];

		connection->endpoint = (struct transport_endpoint *)&fake_send_endpoints[index];
		connection->hello_heard = TRUE;
		connection->file_count = FAKE_FILES;
		connection->download_file[0] = 0;
		connection->download_file[1] = index ? NONE : 1;
		connection->catalog_file[0] = NONE;
		connection->catalog_file[1] = index ? 0 : NONE;
		fake_sent_size[index] = fake_parsed[index] = 0;
		fake_queue_count[index] = 0;
	}
	fake_block_bytes = 0;
	fake_upload_limit = fake_below(2) ? MAP_SHARE_BLOCK_BYTES * 4 : 0x100000;
	globals->upload_tokens = 0;
	globals->upload_at = fake_now;
	globals->next_connection = 0;
	for (round = 0; round < SERVING_ROUNDS && !failure; round++)
	{
		long requests = fake_below(4);

		while (requests-- > 0 && !failure)
		{
			if (!fake_request_once((short)fake_below(FAKE_SENDERS)))
				failure = "a request was answered wrongly";
		}
		for (index = 0; index < FAKE_SENDERS; index++)
			fake_send_blocked[index] = fake_below(4) == 0;
		fake_send_stutters = fake_below(2) != 0;
		if (!failure && !fake_serve_once(&allowed, fake_below(4) ? (unsigned long)fake_below(200) : 0))
			failure = "what was served was not what was asked for, or more than the upload limit lets through";
	}
	fake_send_stutters = FALSE;
	for (index = 0; index < FAKE_SENDERS; index++)
		fake_send_blocked[index] = FALSE;
	for (round = 0; round < DRAIN_ROUNDS && !failure && (fake_queue_count[0] || fake_queue_count[1]); round++)
	{
		if (!fake_serve_once(&allowed, 1000))
			failure = "what was served at the end was not what was asked for";
	}
	for (index = 0; index < FAKE_SENDERS && !failure; index++)
	{
		struct connection *connection = &globals->connections[index];
		long frames;

		connection_flush(connection);
		if (!fake_sent_frames(index, TRUE, NONE, NONE, &frames) || frames || connection->serving_count ||
			connection->output_size || !connection->used)
		{
			failure = "pieces asked for were never all served";
		}
	}
	fake_download_end();
	return failure;
}

/* The timers, each at its edge: a millisecond before, the connection
stays; at the time, it goes. */
static struct connection *fake_timer_connection(void)
{
	struct connection *connection;

	fake_now += 1000;
	connection = fake_plain_download_begin();
	connection->endpoint = (struct transport_endpoint *)&fake_send_endpoints[0];
	connection->created_at = connection->opened_at = connection->heard_at = connection->sent_at = fake_now;
	fake_sent_size[0] = fake_parsed[0] = 0;
	fake_send_blocked[0] = fake_send_stutters = FALSE;
	fake_pending_size = fake_pending_read = 0;
	return connection;
}

/* (heard: whether the other end goes on being heard from meanwhile; fresh:
another time that goes on being renewed) */
static boolean fake_closes_at(struct connection *connection, unsigned long at, boolean heard, unsigned long *fresh)
{
	unsigned long step;
	boolean closed = FALSE;

	for (step = 0; step < 2; step++)
	{
		if (closed)
			return FALSE;
		fake_now = at - 1 + step;
		if (heard)
			connection->heard_at = fake_now;
		if (fresh)
			*fresh = fake_now;
		connections_update();
		closed = !connection->used;
	}
	fake_download_end();
	return closed;
}

static char const *fake_timers(void)
{
	struct download *download = &map_share_globals.download;
	struct connection *connection;
	boolean right;

	connection = fake_timer_connection();
	connection->state = _connection_connecting;
	fake_connect_decided = FALSE;
	if (!fake_closes_at(connection, fake_now + CONNECT_TIMEOUT, FALSE, NULL))
		return "a connect that never ended was not given up at its time";

	connection = fake_timer_connection();
	connection->state = _connection_connecting;
	fake_connect_decided = TRUE;
	fake_connect_made = FALSE;
	connections_update();
	right = !connection->used;
	fake_download_end();
	if (!right)
		return "a connect that failed was kept";

	connection = fake_timer_connection();
	connection->state = _connection_connecting;
	fake_connect_made = TRUE;
	connections_update();
	right = connection->used && connection->state == _connection_open && connection->opened_at == fake_now &&
		fake_sent_size[0] >= 5 && fake_sent[0][4] == _frame_hello;
	fake_download_end();
	if (!right)
		return "a connect that was made did not open with a hello";

	connection = fake_timer_connection();
	if (!fake_closes_at(connection, fake_now + HELLO_TIMEOUT, TRUE, NULL))
		return "a connection without a hello was not closed at its time";

	connection = fake_timer_connection();
	connection->hello_heard = TRUE;
	if (!fake_closes_at(connection, fake_now + CONNECTION_IDLE_TIMEOUT, FALSE, NULL))
		return "a silent connection was not closed at its time";

	connection = fake_timer_connection();
	connection->hello_heard = TRUE;
	connection->request_count = 1;
	connection->requests[0].file = 0;
	connection->requests[0].piece = 0;
	connection->requests[0].asked_at = fake_now;
	if (!fake_closes_at(connection, fake_now + REQUEST_TIMEOUT, TRUE, NULL))
		return "a piece that did not come was not given up at its time";

	connection = fake_timer_connection();
	connection->hello_heard = TRUE;
	download->files[0].hashes_connection = 0;
	download->files[0].hashes_asked_at = download->files[0].hashes_started_at = fake_now;
	if (!fake_closes_at(connection, fake_now + REQUEST_TIMEOUT, TRUE, NULL))
		return "hashes that stopped coming were not given up at their time";

	connection = fake_timer_connection();
	connection->hello_heard = TRUE;
	download->files[0].hashes_connection = 0;
	download->files[0].hashes_asked_at = download->files[0].hashes_started_at = fake_now;
	if (!fake_closes_at(connection, fake_now + HASHES_TIMEOUT, TRUE, &download->files[0].hashes_asked_at))
		return "hashes that came too slowly were not given up at their time";

	connection = fake_timer_connection();
	connection->hello_heard = TRUE;
	connections_update();
	right = connection->used && !connection->output_size && connection->sent_at == fake_now;
	if (right)
	{
		unsigned long sent_at = fake_now;

		fake_sent_size[0] = 0;
		fake_now = connection->heard_at = sent_at + KEEP_ALIVE_INTERVAL - 1;
		connections_update();
		right = connection->used && !fake_sent_size[0] && !connection->output_size;
		fake_now = connection->heard_at = sent_at + KEEP_ALIVE_INTERVAL;
		connections_update();
		right = right && connection->used && fake_sent_size[0] == 5 && get_long(fake_sent[0]) == 1 &&
			fake_sent[0][4] == _frame_keep_alive;
		connections_update();
		right = right && fake_sent_size[0] == 5;
	}
	fake_download_end();
	if (!right)
		return "a quiet connection was not kept alive at its time, or was more than once";
	return NULL;
}

int main(int argc, char **argv)
{
	unsigned long seed = argc > 1 ? strtoul(argv[1], NULL, 10) : 1;
	long downloads = argc > 2 ? atol(argv[2]) : 100;
	long download_number;
	long frame;
	long finished = 0;
	long pieces = 0;
	boolean right;
	short reads;
	long honest;
	long flood;
	boolean refused_admitted;
	boolean other_admitted;
	boolean whole;
	char const *failure;

	fake_random_state = seed ? seed : 1;
	honest = fake_honest_download();
	printf("honest %ld updates\n", honest);
	flood = fake_flood(&whole);
	if (honest == NONE || !whole)
	{
		printf("the plain download did not end, or frames were lost: honest %ld, flood whole %d\n", honest, (int)whole);
		return CHECK_FAILED;
	}
	if (flood > MAXIMUM_FRAMES_PER_READ)
	{
		printf("one update handled %ld frames of one connection, more than %d\n", flood, (int)MAXIMUM_FRAMES_PER_READ);
		return CHECK_FAILED;
	}
	printf("flood %ld frames in one update\n", flood);
	fake_wrong_piece_then_accept(&refused_admitted, &other_admitted);
	if (refused_admitted || !other_admitted)
	{
		printf("after a piece that was not the map's: its address let in again %d, another address let in %d\n",
			(int)refused_admitted, (int)other_admitted);
		return CHECK_FAILED;
	}
	if (fake_repeated_hello())
	{
		printf("a file listed twice in a hello was matched twice, or the first of them not at all\n");
		return CHECK_FAILED;
	}
	failure = fake_serving();
	if (!failure)
		failure = fake_timers();
	if (failure)
	{
		printf("%s\n", failure);
		return CHECK_FAILED;
	}
	for (download_number = 0; download_number < downloads; download_number++)
	{
		fake_download_begin();
		fake_noise = fake_below(3) ? 400 : 15;
		for (frame = 0; frame < FRAMES_PER_DOWNLOAD && !fake_ended; frame++)
		{
			short index = (short)fake_below(4);
			struct connection *connection = &map_share_globals.connections[index];

			if (!connection->used)
				connection = fake_connection_new(index);
			fake_pending_size = fake_pending_read = 0;
			right = FALSE;
			/* (a few frames at once, of which the first may close it) */
			do
			{
				/* (one right frame at most: a second would repeat the first,
				built as it is from what has been read so far) */
				if (right || !fake_below(fake_noise) || !fake_right_frame(connection))
					fake_any_frame();
				else
					right = TRUE;
			} while (!fake_below(fake_noise) && fake_pending_size < FUZZ_PENDING_BYTES - 0x8010);
			/* (what it was sent goes, or now and then stays in its way) */
			if (fake_below(10))
				connection->output_size = 0;
			fake_now += (unsigned long)fake_below(50);
			/* (until it has read all of it: it reads so much a call) */
			for (reads = 0; reads < 64 && connection->used && fake_pending_read < fake_pending_size; reads++)
				connection_read(connection);
			if (connection->used && connection->hello_heard && !fake_ended)
				connection_ask(connection);
			fake_checks(seed, download_number, frame);
			/* (the real update ends a download that has every piece) */
			if (!fake_ended && map_share_globals.download.files[0].have_count == map_share_globals.download.files[0].piece_count &&
				map_share_globals.download.files[1].have_count == map_share_globals.download.files[1].piece_count)
			{
				download_finish();
			}
		}
		finished += fake_ended;
		pieces += map_share_globals.download.files[0].have_count + map_share_globals.download.files[1].have_count;
		fake_download_end();
	}
	/* (frames that were all refused would test nothing) */
	if (downloads >= 100 && (finished < downloads / 20 || pieces < downloads))
	{
		printf("only %ld of %ld downloads ended and %ld pieces arrived: the frames do not reach the code\n", finished,
			downloads, pieces);
		return CHECK_FAILED;
	}
	printf("%ld downloads, %ld ended, %ld pieces\n", downloads, finished, pieces);
	return 0;
}
