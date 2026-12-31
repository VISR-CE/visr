/* The cloud save rules (cloud_saves.h). */
#include "cloud_saves.h"
#include "saved_game_image.h"
#include "save_writer.h"
#include "stock_maps.h"

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

#define CHECKPOINT_FILE "savegame.bin"
#define META_FILE "SaveMeta.xbx"
#define PROFILE_FILE "blam.sav"
#define VARIANT_FILE "blam.lst"
#define SAVE_FILE_SIZE 512
#define TEMP_PREFIX ".cloud-"

/* every file this engine puts under the save root goes through the one writer of save files */
static const struct save_writer_io *cloud_save_io = &save_writer_posix_io;

void cloud_saves_set_save_io(const struct save_writer_io *io)
{
	cloud_save_io = io ? io : &save_writer_posix_io;
}
#define PAYLOAD_MAGIC "VISRSAV1"
#define MAX_BASES (CLOUD_MAX_SLOTS * 3)
#define MAX_NOTICES 16
#define DELETES_NOTE_SIZE 48  /* the name of a note of profiles removed on this device */
#define STATE_HEADER "visr-cloud-saves\t1"

/* ---------- SHA-256 */

struct sha256
{
	uint32_t state[8];
	uint64_t length;
	uint8_t block[64];
	size_t used;
};

static const uint32_t sha256_k[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98,
	0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
	0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8,
	0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
	0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819,
	0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
	0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
	0xc67178f2 };

static uint32_t rotr(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }

static void sha256_block(struct sha256 *sha, const uint8_t *p)
{
	uint32_t w[64], a, b, c, d, e, f, g, h;
	int i;

	for (i = 0; i < 16; i++)
		w[i] = (uint32_t)p[i * 4] << 24 | (uint32_t)p[i * 4 + 1] << 16 | (uint32_t)p[i * 4 + 2] << 8 | p[i * 4 + 3];
	for (; i < 64; i++)
	{
		uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
		uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);

		w[i] = w[i - 16] + s0 + w[i - 7] + s1;
	}
	a = sha->state[0]; b = sha->state[1]; c = sha->state[2]; d = sha->state[3];
	e = sha->state[4]; f = sha->state[5]; g = sha->state[6]; h = sha->state[7];
	for (i = 0; i < 64; i++)
	{
		uint32_t t1 = h + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + sha256_k[i] + w[i];
		uint32_t t2 = (rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));

		h = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
	}
	sha->state[0] += a; sha->state[1] += b; sha->state[2] += c; sha->state[3] += d;
	sha->state[4] += e; sha->state[5] += f; sha->state[6] += g; sha->state[7] += h;
}

static void sha256_begin(struct sha256 *sha)
{
	static const uint32_t initial[8] = { 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
		0x1f83d9ab, 0x5be0cd19 };

	memcpy(sha->state, initial, sizeof(initial));
	sha->length = 0;
	sha->used = 0;
}

static void sha256_add(struct sha256 *sha, const void *data, size_t size)
{
	const uint8_t *p = data;

	sha->length += size;
	if (sha->used)
	{
		size_t take = 64 - sha->used < size ? 64 - sha->used : size;

		memcpy(sha->block + sha->used, p, take);
		sha->used += take; p += take; size -= take;
		if (sha->used < 64)
			return;
		sha256_block(sha, sha->block);
		sha->used = 0;
	}
	for (; size >= 64; p += 64, size -= 64)
		sha256_block(sha, p);
	if (size)
		memcpy(sha->block, p, size);
	sha->used = size;
}

static void sha256_end(struct sha256 *sha, uint8_t digest[32])
{
	uint64_t bits = sha->length * 8;
	uint8_t pad[72] = { 0x80 }, tail[8];
	size_t pad_size = (sha->used < 56 ? 56 : 120) - sha->used;
	int i;

	for (i = 0; i < 8; i++)
		tail[i] = (uint8_t)(bits >> (56 - 8 * i));
	sha256_add(sha, pad, pad_size);
	sha256_add(sha, tail, 8);
	for (i = 0; i < 8; i++)
	{
		digest[i * 4] = (uint8_t)(sha->state[i] >> 24); digest[i * 4 + 1] = (uint8_t)(sha->state[i] >> 16);
		digest[i * 4 + 2] = (uint8_t)(sha->state[i] >> 8); digest[i * 4 + 3] = (uint8_t)sha->state[i];
	}
}

static void hex_of(const uint8_t *bytes, size_t count, char *hex)
{
	size_t i;

	for (i = 0; i < count; i++)
		snprintf(hex + i * 2, 3, "%02x", bytes[i]);
}

void cloud_sha256_hex(const uint8_t *data, size_t size, char hex[CLOUD_HASH_SIZE])
{
	struct sha256 sha;
	uint8_t digest[32];

	sha256_begin(&sha);
	sha256_add(&sha, data, size);
	sha256_end(&sha, digest);
	hex_of(digest, 32, hex);
}

/* ---------- small helpers */

static void copy_text(char *out, size_t size, const char *text)
{
	snprintf(out, size, "%s", text ? text : "");
}

int cloud_slot_id_valid(const char *id)
{
	int i;

	for (i = 0; i < 12; i++)
		if (!((id[i] >= '0' && id[i] <= '9') || (id[i] >= 'A' && id[i] <= 'F')))
			return 0;
	return id[12] == 0;
}

static int key_valid(const char *key)
{
	int i;

	for (i = 0; i < 12; i++)
		if (!((key[i] >= '0' && key[i] <= '9') || (key[i] >= 'a' && key[i] <= 'f')))
			return 0;
	return key[12] == 0;
}

int cloud_file_name_valid(const char *name)
{
	size_t length = strlen(name), i;

	if (!length || length >= CLOUD_NAME_SIZE || name[0] == '.')
		return 0;
	for (i = 0; i < length; i++)
		if (!isalnum((unsigned char)name[i]) && name[i] != '.' && name[i] != '_' && name[i] != '-')
			return 0;
	return 1;
}

/* slot-<id> or save-<id>-<key>: writes the slot (and the key, "" for a profile); 0 when it is neither */
static int unit_parse(const char *unit, char *slot, char *key)
{
	if (strlen(unit) == 17 && !strncmp(unit, "slot-", 5))
	{
		memcpy(slot, unit + 5, 13);
		key[0] = 0;
		return cloud_slot_id_valid(slot);
	}
	if (strlen(unit) == 30 && !strncmp(unit, "save-", 5) && unit[17] == '-')
	{
		memcpy(slot, unit + 5, 12); slot[12] = 0;
		memcpy(key, unit + 18, 13);
		return cloud_slot_id_valid(slot) && key_valid(key);
	}
	return 0;
}

int cloud_meta_get(const char *meta, const char *key, char *value, size_t size)
{
	size_t key_length = strlen(key);
	const char *line = meta;

	if (size)
		value[0] = 0;
	while (line && *line)
	{
		const char *end = strchr(line, '\n');
		size_t length = end ? (size_t)(end - line) : strlen(line);

		if (length > key_length && !strncmp(line, key, key_length) && line[key_length] == '=')
		{
			size_t take = length - key_length - 1;

			if (take >= size)
				take = size ? size - 1 : 0;
			if (size)
			{
				memcpy(value, line + key_length + 1, take);
				value[take] = 0;
			}
			return 1;
		}
		line = end ? end + 1 : NULL;
	}
	return 0;
}

/* appends key=value, the value without line breaks */
static void meta_add(char *meta, const char *key, const char *value)
{
	size_t used = strlen(meta);
	size_t i;

	if (used + strlen(key) + strlen(value) + 3 > CLOUD_META_SIZE)
		return;
	used += (size_t)snprintf(meta + used, CLOUD_META_SIZE - used, "%s=", key);
	for (i = 0; value[i]; i++)
		meta[used++] = (unsigned char)value[i] < 0x20 ? ' ' : value[i];
	meta[used++] = '\n';
	meta[used] = 0;
}

static void meta_add_number(char *meta, const char *key, long long value)
{
	char text[32];

	snprintf(text, sizeof(text), "%lld", value);
	meta_add(meta, key, text);
}

/* replaces (or adds) one key */
static void meta_set(char *meta, const char *key, const char *value)
{
	char out[CLOUD_META_SIZE] = "";
	size_t key_length = strlen(key);
	const char *line = meta;

	while (line && *line)
	{
		const char *end = strchr(line, '\n');
		size_t length = end ? (size_t)(end - line) : strlen(line);

		if (!(length > key_length && !strncmp(line, key, key_length) && line[key_length] == '=') &&
			strlen(out) + length + 2 <= CLOUD_META_SIZE)
		{
			strncat(out, line, length);
			strcat(out, "\n");
		}
		line = end ? end + 1 : NULL;
	}
	meta_add(out, key, value);
	memcpy(meta, out, CLOUD_META_SIZE);
}

static long long meta_number(const char *meta, const char *key)
{
	char text[32];

	return cloud_meta_get(meta, key, text, sizeof(text)) ? strtoll(text, NULL, 10) : 0;
}

/* ---------- the game's files */

/* the campaign level a map is (its order in the campaign, stock_maps.h), or -1 */
static int campaign_level(const char *map)
{
	const char *name = strrchr(map, '\\');
	int count;
	const struct stock_map *maps = stock_maps(&count);
	int i;
	int level = 0;

	name = name ? name + 1 : map;
	for (i = 0; i < count; i++)
	{
		if (!(maps[i].flags & STOCK_MAP_CAMPAIGN))
			continue;
		if (!strcmp(name, maps[i].file))
			return level;
		level++;
	}
	return -1;
}

const char *cloud_level_title(const char *map)
{
	const char *name = strrchr(map, '\\');
	const struct stock_map *stock;

	name = name ? name + 1 : map;
	stock = campaign_level(map) < 0 ? NULL : stock_map_named(name, strlen(name));
	return stock ? stock->display_name : map;
}

/* the saved game's header and checksum (saved_game_image.h, shared with the saved game writer) */
enum
{
	HEADER_LAYOUT = SAVED_GAME_HEADER_LAYOUT,
	HEADER_MAP = SAVED_GAME_HEADER_MAP,
	HEADER_MAP_SIZE = SAVED_GAME_HEADER_MAP_SIZE,
	HEADER_BUILD = SAVED_GAME_HEADER_BUILD,
	HEADER_BUILD_SIZE = SAVED_GAME_HEADER_BUILD_SIZE,
	HEADER_DIFFICULTY = SAVED_GAME_HEADER_DIFFICULTY,
	HEADER_MAP_CHECKSUM = SAVED_GAME_HEADER_MAP_CHECKSUM,
	HEADER_CHECKSUM = SAVED_GAME_HEADER_CHECKSUM,
	HEADER_SIZE = SAVED_GAME_HEADER_SIZE,
};

static uint32_t read_u32(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }

int cloud_checkpoint_check(const uint8_t *data, size_t size)
{
	uint32_t crc;
	size_t i;

	if (size < HEADER_SIZE)
		return -1;
	/* the checksum is over the file with its own field zero */
	crc = saved_game_image_checksum(data, size);
	if (crc == read_u32(data + HEADER_CHECKSUM) && data[HEADER_MAP])
		return 1;
	for (i = 0; i < size; i++)
		if (data[i])
			return -1;
	return 0;
}

/* A valid saved game's summary, and its key: what the game requires of a saved game before it
   loads it (the disc's build, the game state's layout checksum and size, the map file's checksum:
   game_state_header_valid), and the version this build gives the contents, which nothing in the
   file says. Saved games with different keys are different records and never replace each other. */
static void checkpoint_describe(const uint8_t *data, size_t size, int version, char key[CLOUD_KEY_SIZE],
	struct cloud_summary *summary)
{
	char text[HEADER_BUILD_SIZE + 96], hash[CLOUD_HASH_SIZE];

	memcpy(summary->checkpoint_map, data + HEADER_MAP, sizeof(summary->checkpoint_map) - 1);
	summary->checkpoint_map[sizeof(summary->checkpoint_map) - 1] = 0;
	memcpy(summary->game_build, data + HEADER_BUILD, HEADER_BUILD_SIZE - 1);
	summary->game_build[HEADER_BUILD_SIZE - 1] = 0;
	summary->checkpoint = 1;
	summary->checkpoint_level = campaign_level(summary->checkpoint_map);
	summary->difficulty = (int16_t)(data[HEADER_DIFFICULTY] | data[HEADER_DIFFICULTY + 1] << 8);
	summary->state_layout = read_u32(data + HEADER_LAYOUT);
	summary->state_size = (long long)size;
	snprintf(text, sizeof(text), "%s|%08lx|%zu|%08lx|%d", summary->game_build, summary->state_layout, size,
		(unsigned long)read_u32(data + HEADER_MAP_CHECKSUM), version);
	cloud_sha256_hex((const uint8_t *)text, strlen(text), hash);
	memcpy(key, hash, 12);
	key[12] = 0;
}

/* struct player_profile at the head of blam.sav (source/saved games/player_profile.h) */
enum
{
	PROFILE_NAME_CHARACTERS = 12,
	PROFILE_LEVEL_FLAGS = 0x1c,
	PROFILE_LEVELS = 10,
	PROFILE_MINIMUM_SIZE = 0x30,
};

/* UTF-16LE to UTF-8, the Basic Multilingual Plane (the Xbox keyboard's) */
static void utf16_text(const uint8_t *data, size_t characters, char *out, size_t size)
{
	size_t i, used = 0;

	for (i = 0; i < characters && used + 4 < size; i++)
	{
		unsigned code = data[i * 2] | data[i * 2 + 1] << 8;

		if (!code)
			break;
		if (code < 0x20 || (code >= 0xd800 && code < 0xe000))
			code = '?';
		if (code < 0x80)
			out[used++] = (char)code;
		else if (code < 0x800)
		{
			out[used++] = (char)(0xc0 | code >> 6);
			out[used++] = (char)(0x80 | (code & 0x3f));
		}
		else
		{
			out[used++] = (char)(0xe0 | code >> 12);
			out[used++] = (char)(0x80 | ((code >> 6) & 0x3f));
			out[used++] = (char)(0x80 | (code & 0x3f));
		}
	}
	out[used] = 0;
}

int cloud_summary_compare(const struct cloud_summary *a, const struct cloud_summary *b)
{
	if (a->profile && b->profile && a->levels != b->levels)
		return a->levels > b->levels ? 1 : -1;
	if (a->checkpoint && b->checkpoint && a->checkpoint_level != b->checkpoint_level)
		return a->checkpoint_level > b->checkpoint_level ? 1 : -1;
	if (a->modified != b->modified)
		return a->modified > b->modified ? 1 : -1;
	return 0;
}

static void summary_to_meta(const struct cloud_summary *summary, char *meta)
{
	meta_add(meta, "player", summary->player);
	meta_add(meta, "device", summary->device);
	meta_add_number(meta, "profile", summary->profile);
	meta_add_number(meta, "levels", summary->levels);
	meta_add_number(meta, "checkpoint", summary->checkpoint);
	meta_add_number(meta, "checkpointLevel", summary->checkpoint_level);
	meta_add(meta, "checkpointMap", summary->checkpoint_map);
	meta_add_number(meta, "difficulty", summary->difficulty);
	meta_add(meta, "gameBuild", summary->game_build);
	meta_add_number(meta, "stateLayout", (long long)summary->state_layout);
	meta_add_number(meta, "stateSize", summary->state_size);
	meta_add_number(meta, "modified", summary->modified);
}

static void summary_from_meta(const char *meta, struct cloud_summary *summary)
{
	memset(summary, 0, sizeof(*summary));
	cloud_meta_get(meta, "player", summary->player, sizeof(summary->player));
	cloud_meta_get(meta, "device", summary->device, sizeof(summary->device));
	summary->profile = (int)meta_number(meta, "profile");
	summary->levels = (int)meta_number(meta, "levels");
	summary->checkpoint = (int)meta_number(meta, "checkpoint");
	summary->checkpoint_level = (int)meta_number(meta, "checkpointLevel");
	cloud_meta_get(meta, "checkpointMap", summary->checkpoint_map, sizeof(summary->checkpoint_map));
	summary->difficulty = (int)meta_number(meta, "difficulty");
	cloud_meta_get(meta, "gameBuild", summary->game_build, sizeof(summary->game_build));
	summary->state_layout = (unsigned long)meta_number(meta, "stateLayout");
	summary->state_size = meta_number(meta, "stateSize");
	summary->modified = meta_number(meta, "modified");
}

/* ---------- a unit's files in memory, and its payload */

struct unit_file
{
	char name[CLOUD_NAME_SIZE];
	uint8_t *data;
	size_t size;
};

struct unit_files
{
	int count;
	struct unit_file files[CLOUD_MAX_FILES];
};

static void files_free(struct unit_files *files)
{
	int i;

	for (i = 0; i < files->count; i++)
		free(files->files[i].data);
	files->count = 0;
}

static int file_order(const void *a, const void *b)
{
	return strcmp(((const struct unit_file *)a)->name, ((const struct unit_file *)b)->name);
}

/* the unit's hash: its files' names, sizes and contents, in name order */
static void files_hash(struct unit_files *files, char hash[CLOUD_HASH_SIZE])
{
	struct sha256 sha;
	uint8_t digest[32];
	int i, b;

	qsort(files->files, (size_t)files->count, sizeof(files->files[0]), file_order);
	sha256_begin(&sha);
	for (i = 0; i < files->count; i++)
	{
		uint8_t size[8];

		for (b = 0; b < 8; b++)
			size[b] = (uint8_t)((uint64_t)files->files[i].size >> (8 * b));
		sha256_add(&sha, files->files[i].name, strlen(files->files[i].name) + 1);
		sha256_add(&sha, size, 8);
		sha256_add(&sha, files->files[i].data, files->files[i].size);
	}
	sha256_end(&sha, digest);
	hex_of(digest, 32, hash);
}

static void put_u64(uint8_t *p, uint64_t value)
{
	int b;

	for (b = 0; b < 8; b++)
		p[b] = (uint8_t)(value >> (8 * b));
}

static uint64_t get_u64(const uint8_t *p)
{
	uint64_t value = 0;
	int b;

	for (b = 0; b < 8; b++)
		value |= (uint64_t)p[b] << (8 * b);
	return value;
}

/* magic, the raw size, then deflated: a count, each file's name, size and bytes */
static int payload_pack(const struct unit_files *files, uint8_t **payload, size_t *payload_size)
{
	size_t raw_size = 1, used = 0, capacity;
	uint8_t *raw, *out;
	z_stream stream;
	int i, result;

	for (i = 0; i < files->count; i++)
		raw_size += 1 + strlen(files->files[i].name) + 8 + files->files[i].size;
	raw = malloc(raw_size);
	if (!raw)
		return 0;
	raw[used++] = (uint8_t)files->count;
	for (i = 0; i < files->count; i++)
	{
		size_t name_length = strlen(files->files[i].name);

		raw[used++] = (uint8_t)name_length;
		memcpy(raw + used, files->files[i].name, name_length); used += name_length;
		put_u64(raw + used, files->files[i].size); used += 8;
		memcpy(raw + used, files->files[i].data, files->files[i].size); used += files->files[i].size;
	}
	memset(&stream, 0, sizeof(stream));
	if (deflateInit(&stream, 6) != Z_OK)
	{
		free(raw);
		return 0;
	}
	capacity = deflateBound(&stream, (uLong)raw_size) + 16;
	out = malloc(capacity);
	if (!out)
	{
		deflateEnd(&stream);
		free(raw);
		return 0;
	}
	memcpy(out, PAYLOAD_MAGIC, 8);
	put_u64(out + 8, raw_size);
	stream.next_in = raw; stream.avail_in = (uInt)raw_size;
	stream.next_out = out + 16; stream.avail_out = (uInt)(capacity - 16);
	result = deflate(&stream, Z_FINISH);
	*payload_size = 16 + stream.total_out;
	deflateEnd(&stream);
	free(raw);
	if (result != Z_STREAM_END)
	{
		free(out);
		return 0;
	}
	*payload = out;
	return 1;
}

/* drops the save writer's own files and hashes what is left: what this build would call the same unit */
static void files_drop_writers_own(struct unit_files *files, char hash[CLOUD_HASH_SIZE])
{
	int i, kept = 0;

	for (i = 0; i < files->count; i++)
		if (save_writer_owns_file(files->files[i].name))
			free(files->files[i].data);
		else
			files->files[kept++] = files->files[i];
	files->count = kept;
	files_hash(files, hash);
}

/* a payload from the cloud is checked as untrusted: sizes, names, and the unit's hash */
static int payload_unpack(const uint8_t *payload, size_t payload_size, const char *expected_hash, struct unit_files *files)
{
	uint64_t raw_size;
	uint8_t *raw;
	uLongf out_size;
	size_t used = 1;
	char hash[CLOUD_HASH_SIZE];
	int count, i, j;

	files->count = 0;
	if (payload_size < 17 || memcmp(payload, PAYLOAD_MAGIC, 8))
		return 0;
	raw_size = get_u64(payload + 8);
	if (!raw_size || raw_size > CLOUD_MAX_SLOT_BYTES + 4096)
		return 0;
	raw = malloc((size_t)raw_size);
	if (!raw)
		return 0;
	out_size = (uLongf)raw_size;
	if (uncompress(raw, &out_size, payload + 16, (uLong)(payload_size - 16)) != Z_OK || out_size != raw_size)
	{
		free(raw);
		return 0;
	}
	count = raw[0];
	if (count < 1 || count > CLOUD_MAX_FILES)
	{
		free(raw);
		return 0;
	}
	for (i = 0; i < count; i++)
	{
		struct unit_file *file = &files->files[files->count];
		size_t name_length;
		uint64_t size;

		if (used + 1 > raw_size)
			break;
		name_length = raw[used++];
		if (!name_length || name_length >= CLOUD_NAME_SIZE || used + name_length + 8 > raw_size)
			break;
		memcpy(file->name, raw + used, name_length); file->name[name_length] = 0; used += name_length;
		size = get_u64(raw + used); used += 8;
		if (size > raw_size - used || !cloud_file_name_valid(file->name))
			break;
		for (j = 0; j < files->count; j++)
			if (!strcasecmp(files->files[j].name, file->name))
				break;
		if (j < files->count)
			break;
		file->data = malloc(size ? (size_t)size : 1);
		if (!file->data)
			break;
		memcpy(file->data, raw + used, (size_t)size); file->size = (size_t)size; used += (size_t)size;
		files->count++;
	}
	free(raw);
	if (i < count || used != raw_size)
	{
		files_free(files);
		return 0;
	}
	files_hash(files, hash);
	if (strcmp(hash, expected_hash))
	{
		files_free(files);
		return 0;
	}
	return 1;
}

/* ---------- local slots */

enum local_status
{
	LOCAL_ABSENT,     /* no directory, or one that is not a slot yet (no SaveMeta.xbx) */
	LOCAL_OK,
	LOCAL_BUSY,       /* being written; look again later */
	LOCAL_FOREIGN,    /* holds something these rules do not cover: left alone entirely */
};

struct saved_game_cache
{
	char slot[CLOUD_SLOT_ID_SIZE];
	char signature[64];                /* size and time of the file this describes */
	int check;                         /* cloud_checkpoint_check */
	char hash[CLOUD_HASH_SIZE], key[CLOUD_KEY_SIZE];
	struct cloud_summary summary;
};

struct local_slot
{
	char id[CLOUD_SLOT_ID_SIZE];
	enum local_status status;
	struct unit_files profile;         /* every file but the saved game */
	char profile_hash[CLOUD_HASH_SIZE];
	int writers_files;                 /* the save writer has files of its own beside them (save_writer_owns_file) */
	struct cloud_summary profile_summary;
	int saved_game;                    /* 1 valid, 0 none (absent or all zeros), -1 neither or busy */
	char saved_game_hash[CLOUD_HASH_SIZE], saved_game_key[CLOUD_KEY_SIZE];
	struct cloud_summary saved_game_summary;
};

struct cloud_engine
{
	struct cloud_config config;
	struct cloud_store store;
	char *save_root, *state_path, *device, *platform, *app, *image;

	/* the state file */
	char device_id[33];
	char account[CLOUD_HASH_SIZE], pending_account[CLOUD_HASH_SIZE];
	char epoch[33];                    /* the name in the zone's marker, when the bases were made; "" for none seen */
	int paused;                        /* 0, or the CLOUD_STATE_ it waits in */
	int quota_noticed, newer_noticed;
	/* hash: the version this device last had in common with the cloud ("" for none yet). sent: a
	   version whose upload was begun; the cloud holding it means the upload arrived, whatever the reply.
	   unproven: made by a build that could not tell one zone from the next, and the cloud's record is another since:
	   it moved on from this version, or it never knew it (bases_doubt) */
	struct
	{
		char unit[CLOUD_RECORD_NAME_SIZE], hash[CLOUD_HASH_SIZE], tag[CLOUD_TAG_SIZE], sent[CLOUD_HASH_SIZE];
		int unproven;
	} bases[MAX_BASES];
	int base_count;
	struct { char slot[CLOUD_SLOT_ID_SIZE], hash[CLOUD_HASH_SIZE]; } deletes[CLOUD_MAX_SLOTS];
	int delete_count;
	/* The deletion notes taken from the game are in `deletes` and have not reached the state file yet: the taken file
	   stays until they have. They are read once: a note read again later would be measured against what the device
	   holds by then, and would delete a profile made after it. */
	int deletes_taken;
	char deletes_note[DELETES_NOTE_SIZE];  /* the taken note's name, in the state file until the note is gone: an app
	                                          that ended between the two does not read it again */
	struct { char slot[CLOUD_SLOT_ID_SIZE], key[CLOUD_KEY_SIZE]; } keys[CLOUD_MAX_SLOTS];
	int key_count;
	/* What a profile's record holds without the save writer's own files (save_writer_owns_file), which earlier
	   builds uploaded with it: the newest record looked into of each unit, by the record's hash. A fact about
	   those bytes, so it is true in any account and never has to be forgotten. */
	struct { char unit[CLOUD_RECORD_NAME_SIZE], record[CLOUD_HASH_SIZE], content[CLOUD_HASH_SIZE]; } contents[CLOUD_MAX_SLOTS];
	int content_count;
	/* The state file is an earlier build's, whose bases count the save writer's own files: until every slot was read
	   once, a base is also compared with the hash that build would give the slot now. */
	int older_bases, slots_unread;
	/* Downloads begun whose base may not be in the state file yet. written: what the unit hashes to once its files are
	   the download's; content: the base it then has. Saved before the files change, so an app that ends in between
	   finds at the next launch that the files are iCloud's, not progress made here. */
	struct { char unit[CLOUD_RECORD_NAME_SIZE], written[CLOUD_HASH_SIZE], content[CLOUD_HASH_SIZE]; } receiving[MAX_BASES];
	int receiving_count;
	/* the saved games iCloud held at the end of the last pass, by record and version: what a deletion of their profile
	   on this device can have meant to delete, of those this device cannot load and so never had itself */
	struct seen_record { char name[CLOUD_RECORD_NAME_SIZE], hash[CLOUD_HASH_SIZE]; } seen[MAX_BASES];
	int seen_count;
	struct cloud_notice notices[MAX_NOTICES];
	int notice_count;
	int dirty;

	struct saved_game_cache cache[CLOUD_MAX_SLOTS];
	int cache_count;

	/* one pass */
	struct cloud_record *records;
	int record_count;
	long long zone_format;             /* the oldest reader of what this pass writes */
	int launch, settle, pending, quota, newer, failed, uploaded;
	enum cloud_state state;
};

void cloud_engine_local_delete(struct cloud_engine *engine, const char *slot);
static void deletes_take(struct cloud_engine *engine);
static enum cloud_state pass_state(struct cloud_engine *engine);

static void engine_log(struct cloud_engine *engine, const char *format, ...) __attribute__((format(printf, 2, 3)));
static void engine_log(struct cloud_engine *engine, const char *format, ...)
{
	char line[512];
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(line, sizeof(line), format, arguments);
	va_end(arguments);
	if (engine->config.log)
		engine->config.log(engine->config.context, line);
}

static void slot_directory(const char *save_root, const char *id, char *path, size_t size)
{
	snprintf(path, size, "%s/u/UDATA%s%s", save_root, id ? "/" : "", id ? id : "");
}

static uint8_t *read_whole(const char *path, size_t *size, struct stat *before)
{
	struct stat after;
	uint8_t *data;
	size_t used = 0;
	int fd = open(path, O_RDONLY);

	if (fd < 0)
		return NULL;
	if (fstat(fd, before) != 0 || !S_ISREG(before->st_mode) || (uint64_t)before->st_size > CLOUD_MAX_SLOT_BYTES)
	{
		close(fd);
		return NULL;
	}
	data = malloc(before->st_size ? (size_t)before->st_size : 1);
	while (data && used < (size_t)before->st_size)
	{
		ssize_t got = read(fd, data + used, (size_t)before->st_size - used);

		if (got <= 0)
			break;
		used += (size_t)got;
	}
	/* the file as it was when the read began: same size and time after it */
	if (!data || used != (size_t)before->st_size || fstat(fd, &after) != 0 || after.st_size != before->st_size ||
		after.st_mtimespec.tv_sec != before->st_mtimespec.tv_sec || after.st_mtimespec.tv_nsec != before->st_mtimespec.tv_nsec)
	{
		free(data);
		data = NULL;
	}
	close(fd);
	*size = used;
	return data;
}

/* Whether `then` is less than `seconds` from now. A `then` further ahead was noted before the clock was set back:
   nothing waits for the clock to reach it again. */
static int within_seconds(long long now, long long then, int seconds)
{
	return now - then < seconds && then - now < seconds;
}

static int still_settling(const struct stat *st, long long now)
{
	return within_seconds(now, (long long)st->st_mtimespec.tv_sec, CLOUD_SETTLE_SECONDS);
}

static void local_free(struct local_slot *local)
{
	files_free(&local->profile);
}

/* what identifies one version of the saved game file. A modification time alone is not enough: a volume that keeps
   whole seconds (HFS+) gives a rewrite of the same size within the same second the old signature, so a cache keyed on it
   returned the old bytes' hash after the engine had replaced them. The inode number changes with each replace
   (the write is a rename of a new file), and the engine also forgets its cache for a file it writes (cache_forget). */
static void file_signature(const struct stat *st, char *signature, size_t size)
{
	snprintf(signature, size, "%lld:%lld:%ld:%llu", (long long)st->st_size, (long long)st->st_mtimespec.tv_sec,
		(long)st->st_mtimespec.tv_nsec, (unsigned long long)st->st_ino);
}

static void cache_forget(struct cloud_engine *engine, const char *slot)
{
	int i;

	for (i = 0; i < engine->cache_count; i++)
		if (!strcmp(engine->cache[i].slot, slot))
			engine->cache[i].signature[0] = 0;
}

static struct saved_game_cache *cache_for(struct cloud_engine *engine, const char *slot)
{
	int i;

	for (i = 0; i < engine->cache_count; i++)
		if (!strcmp(engine->cache[i].slot, slot))
			return &engine->cache[i];
	if (engine->cache_count == CLOUD_MAX_SLOTS)
		engine->cache_count = 0;
	memset(&engine->cache[engine->cache_count], 0, sizeof(engine->cache[0]));
	copy_text(engine->cache[engine->cache_count].slot, CLOUD_SLOT_ID_SIZE, slot);
	return &engine->cache[engine->cache_count++];
}

/* the saved game's bytes when they are still what the slot was read as; NULL otherwise */
static uint8_t *saved_game_bytes(struct cloud_engine *engine, const struct local_slot *local, size_t *size)
{
	char path[1200], directory[1100], hash[CLOUD_HASH_SIZE];
	struct stat st;
	uint8_t *data;
	struct unit_files one = { .count = 1 };

	slot_directory(engine->save_root, local->id, directory, sizeof(directory));
	snprintf(path, sizeof(path), "%s/%s", directory, CHECKPOINT_FILE);
	data = read_whole(path, size, &st);
	if (!data)
		return NULL;
	copy_text(one.files[0].name, CLOUD_NAME_SIZE, CHECKPOINT_FILE);
	one.files[0].data = data; one.files[0].size = *size;
	files_hash(&one, hash);
	if (strcmp(hash, local->saved_game_hash))
	{
		free(data);
		return NULL;
	}
	return data;
}

/* Reads a slot: its profile files into memory, and what its saved game is (from the cache when
   the file has not changed). settle: files changed in the last seconds make the slot busy. */
static void local_read(struct cloud_engine *engine, const char *id, int settle, struct local_slot *local)
{
	char directory[1100], path[1200];
	long long now = engine->config.now(engine->config.context);
	struct dirent *entry;
	struct stat st;
	int has_meta = 0;
	DIR *dir;

	memset(local, 0, sizeof(*local));
	copy_text(local->id, sizeof(local->id), id);
	slot_directory(engine->save_root, id, directory, sizeof(directory));
	if (lstat(directory, &st) != 0)
		return;
	if (!S_ISDIR(st.st_mode))
	{
		local->status = LOCAL_FOREIGN;
		return;
	}
	if (settle && still_settling(&st, now))
		local->status = LOCAL_BUSY;
	dir = opendir(directory);
	if (!dir)
	{
		local->status = LOCAL_FOREIGN;
		return;
	}
	local->profile_summary.modified = 0;
	while ((entry = readdir(dir)) != NULL)
	{
		struct unit_file *file;
		size_t size;

		if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, ".."))
			continue;
		snprintf(path, sizeof(path), "%s/%s", directory, entry->d_name);
		if (!strncmp(entry->d_name, TEMP_PREFIX, strlen(TEMP_PREFIX)))
		{
			/* a write of ours that did not finish */
			if (engine->launch)
				unlink(path);
			continue;
		}
		if (save_writer_owns_file(entry->d_name))
		{
			local->writers_files = 1;
			continue;
		}
		if (lstat(path, &st) != 0)
		{
			local->status = LOCAL_BUSY;
			continue;
		}
		if (!S_ISREG(st.st_mode) || !cloud_file_name_valid(entry->d_name) || local->profile.count == CLOUD_MAX_FILES ||
			(uint64_t)st.st_size > CLOUD_MAX_SLOT_BYTES)
		{
			local->status = LOCAL_FOREIGN;
			break;
		}
		if (settle && still_settling(&st, now) && local->status != LOCAL_FOREIGN)
			local->status = LOCAL_BUSY;
		if (!strcmp(entry->d_name, CHECKPOINT_FILE))
		{
			struct saved_game_cache *cache = cache_for(engine, id);
			char signature[64];

			file_signature(&st, signature, sizeof(signature));
			if (strcmp(cache->signature, signature) && local->status != LOCAL_BUSY)
			{
				struct stat read_at;
				uint8_t *data = read_whole(path, &size, &read_at);

				if (!data)
				{
					local->saved_game = -1;
					continue;
				}
				memset(&cache->summary, 0, sizeof(cache->summary));
				cache->check = cloud_checkpoint_check(data, size);
				cache->hash[0] = cache->key[0] = 0;
				if (cache->check == 1)
				{
					struct unit_files one = { .count = 1 };

					copy_text(one.files[0].name, CLOUD_NAME_SIZE, CHECKPOINT_FILE);
					one.files[0].data = data; one.files[0].size = size;
					files_hash(&one, cache->hash);
					checkpoint_describe(data, size, engine->config.saved_game_version, cache->key, &cache->summary);
					cache->summary.modified = (long long)read_at.st_mtimespec.tv_sec;
				}
				free(data);
				file_signature(&read_at, cache->signature, sizeof(cache->signature));
			}
			if (!strcmp(cache->signature, signature))
			{
				local->saved_game = cache->check;
				copy_text(local->saved_game_hash, CLOUD_HASH_SIZE, cache->hash);
				copy_text(local->saved_game_key, CLOUD_KEY_SIZE, cache->key);
				local->saved_game_summary = cache->summary;
			}
			else
				local->saved_game = -1;
			continue;
		}
		file = &local->profile.files[local->profile.count];
		file->data = read_whole(path, &size, &st);
		if (!file->data)
		{
			if (local->status != LOCAL_FOREIGN)
				local->status = LOCAL_BUSY;
			continue;
		}
		copy_text(file->name, sizeof(file->name), entry->d_name);
		file->size = size;
		local->profile.count++;
		if ((long long)st.st_mtimespec.tv_sec > local->profile_summary.modified)
			local->profile_summary.modified = (long long)st.st_mtimespec.tv_sec;
		if (!strcmp(entry->d_name, META_FILE))
			has_meta = 1;
	}
	closedir(dir);
	if (local->status == LOCAL_FOREIGN || local->status == LOCAL_BUSY)
	{
		files_free(&local->profile);
		return;
	}
	if (!has_meta)
	{
		/* not a save the game lists (yet) */
		files_free(&local->profile);
		local->saved_game = 0;
		return;
	}
	{
		/* whole as the game writes it: a name, and one 512-byte profile or game type. Anything else
		   is a save being made, removed, or cut short, and never leaves the device */
		int i, bodies = 0, whole = 1;

		for (i = 0; i < local->profile.count; i++)
		{
			const struct unit_file *file = &local->profile.files[i];

			if (!strcmp(file->name, META_FILE))
				whole &= file->size >= 2 && file->size <= 128 && !(file->size & 1);
			else if (!strcmp(file->name, PROFILE_FILE) || !strcmp(file->name, VARIANT_FILE))
			{
				bodies++;
				whole &= file->size == SAVE_FILE_SIZE;
			}
		}
		if (!whole || bodies != 1)
		{
			files_free(&local->profile);
			local->status = LOCAL_BUSY;
			return;
		}
	}
	local->status = LOCAL_OK;
	files_hash(&local->profile, local->profile_hash);
	{
		int i, level;

		for (i = 0; i < local->profile.count; i++)
		{
			const struct unit_file *file = &local->profile.files[i];

			if (!strcmp(file->name, META_FILE))
				utf16_text(file->data, file->size / 2, local->profile_summary.player, sizeof(local->profile_summary.player));
			if (!strcmp(file->name, PROFILE_FILE) && file->size >= PROFILE_MINIMUM_SIZE)
			{
				local->profile_summary.profile = 1;
				for (level = 0; level < PROFILE_LEVELS; level++)
					if (file->data[PROFILE_LEVEL_FLAGS + level])
						local->profile_summary.levels++;
			}
		}
	}
	copy_text(local->profile_summary.device, sizeof(local->profile_summary.device), engine->device);
	copy_text(local->saved_game_summary.device, sizeof(local->saved_game_summary.device), engine->device);
	copy_text(local->saved_game_summary.player, sizeof(local->saved_game_summary.player), local->profile_summary.player);
}

/* the profile's hash as builds before save_writer_owns_file made it: over the writer's files too */
static int local_older_hash(struct cloud_engine *engine, const struct local_slot *local, char hash[CLOUD_HASH_SIZE])
{
	char directory[1100], path[1200];
	struct unit_files files = local->profile;
	struct dirent *entry;
	int i, whole = 1;
	DIR *dir;

	slot_directory(engine->save_root, local->id, directory, sizeof(directory));
	dir = opendir(directory);
	while (dir && (entry = readdir(dir)) != NULL)
	{
		struct unit_file *file = &files.files[files.count];
		struct stat st;

		if (!save_writer_owns_file(entry->d_name) || !cloud_file_name_valid(entry->d_name))
			continue;
		snprintf(path, sizeof(path), "%s/%s", directory, entry->d_name);
		if (files.count == CLOUD_MAX_FILES || !(file->data = read_whole(path, &file->size, &st)))
		{
			whole = 0;
			break;
		}
		copy_text(file->name, sizeof(file->name), entry->d_name);
		files.count++;
	}
	if (dir)
		closedir(dir);
	files_hash(&files, hash);
	/* (hashing put the list in order; the profile's own files are the caller's) */
	for (i = 0; i < files.count; i++)
		if (save_writer_owns_file(files.files[i].name))
			free(files.files[i].data);
	return dir && whole;
}

static int slot_order(const void *a, const void *b) { return strcmp(a, b); }

/* the ids of the directories under UDATA that are named as slots */
static int local_slot_ids(const char *save_root, char ids[][CLOUD_SLOT_ID_SIZE], int capacity)
{
	char directory[1100];
	struct dirent *entry;
	int count = 0;
	DIR *dir;

	slot_directory(save_root, NULL, directory, sizeof(directory));
	dir = opendir(directory);
	if (!dir)
		return 0;
	while ((entry = readdir(dir)) != NULL && count < capacity)
		if (strlen(entry->d_name) == 12 && cloud_slot_id_valid(entry->d_name))
			copy_text(ids[count++], CLOUD_SLOT_ID_SIZE, entry->d_name);
	closedir(dir);
	qsort(ids, (size_t)count, CLOUD_SLOT_ID_SIZE, slot_order);
	return count;
}

int cloud_local_slot_count(const char *save_root)
{
	char ids[CLOUD_MAX_SLOTS][CLOUD_SLOT_ID_SIZE];
	int count = local_slot_ids(save_root, ids, CLOUD_MAX_SLOTS), i, found = 0;

	for (i = 0; i < count; i++)
	{
		char path[1200];

		snprintf(path, sizeof(path), "%s/u/UDATA/%s/%s", save_root, ids[i], META_FILE);
		found += access(path, F_OK) == 0;
	}
	return found;
}

void cloud_local_signatures(const char *save_root, const char *state_path, struct cloud_local_signatures *signatures)
{
	char ids[CLOUD_MAX_SLOTS][CLOUD_SLOT_ID_SIZE], directory[1100], path[1400], line[1500];
	int count = local_slot_ids(save_root, ids, CLOUD_MAX_SLOTS), i;
	struct sha256 all, other;
	uint8_t digest[32];
	struct stat st;

	sha256_begin(&all);
	sha256_begin(&other);
	for (i = 0; i < count; i++)
	{
		struct dirent *entry;
		DIR *dir;

		slot_directory(save_root, ids[i], directory, sizeof(directory));
		dir = opendir(directory);
		if (!dir)
			continue;
		if (stat(directory, &st) == 0)
		{
			/* (a saved game replaced whole changes its folder's time, so "other" leaves the time out: a
			   file added or removed still shows there, by its name) */
			snprintf(line, sizeof(line), "%s %lld.%ld\n", ids[i], (long long)st.st_mtimespec.tv_sec, (long)st.st_mtimespec.tv_nsec);
			sha256_add(&all, line, strlen(line));
		}
		while ((entry = readdir(dir)) != NULL)
		{
			snprintf(path, sizeof(path), "%s/%s", directory, entry->d_name);
			if (entry->d_name[0] == '.' || save_writer_owns_file(entry->d_name) || stat(path, &st) != 0)
				continue;
			/* (the directory's order is not sorted, and need not be: it is the same until something changes) */
			/* (the file's number too: a replaced file of the same size and whole-second time is still another file) */
			snprintf(line, sizeof(line), "%s/%s %lld %lld.%ld %llu\n", ids[i], entry->d_name, (long long)st.st_size,
				(long long)st.st_mtimespec.tv_sec, (long)st.st_mtimespec.tv_nsec, (unsigned long long)st.st_ino);
			sha256_add(&all, line, strlen(line));
			if (!strcmp(entry->d_name, CHECKPOINT_FILE))
				snprintf(line, sizeof(line), "%s/%s\n", ids[i], entry->d_name);
			sha256_add(&other, line, strlen(line));
		}
		closedir(dir);
	}
	snprintf(path, sizeof(path), "%s.deleted", state_path);
	if (stat(path, &st) == 0)
	{
		snprintf(line, sizeof(line), "deleted %lld\n", (long long)st.st_size);
		sha256_add(&all, line, strlen(line));
		sha256_add(&other, line, strlen(line));
	}
	sha256_end(&all, digest);
	hex_of(digest, 32, signatures->all);
	sha256_end(&other, digest);
	hex_of(digest, 32, signatures->other);
}

void cloud_local_signature(const char *save_root, const char *state_path, char hash[CLOUD_HASH_SIZE])
{
	struct cloud_local_signatures signatures;

	cloud_local_signatures(save_root, state_path, &signatures);
	memcpy(hash, signatures.all, CLOUD_HASH_SIZE);
}

int cloud_pacing_due(const struct cloud_pacing *pacing, const struct cloud_local_signatures *signatures, long long now,
	int leaving_the_screen)
{
	/* nothing changed since a pass that left nothing to do */
	if (!strcmp(signatures->all, pacing->idle))
		return 0;
	/* something still waits (no network, files being written) and nothing changed since the last try */
	if (!pacing->idle[0] && pacing->passed && within_seconds(now, pacing->last_pass, CLOUD_RETRY_SECONDS) &&
		!strcmp(signatures->all, pacing->tried))
		return 0;
	/* only saved games changed since a pass that left nothing to do: the game replaces one at every
	   checkpoint, and each would cost a read of the whole file, its hash and an upload. An app that is
	   leaving the screen may not come back, so the newest one goes then */
	if (!leaving_the_screen && pacing->idle[0] && within_seconds(now, pacing->last_pass, CLOUD_CHECKPOINT_SECONDS) &&
		!strcmp(signatures->other, pacing->idle_other))
		return 0;
	return 1;
}

void cloud_pacing_passed(struct cloud_pacing *pacing, const struct cloud_local_signatures *signatures, enum cloud_state state,
	long long now)
{
	int idle = state == CLOUD_STATE_IDLE;

	pacing->passed = 1;
	pacing->last_pass = now;
	memcpy(pacing->tried, signatures->all, CLOUD_HASH_SIZE);
	memcpy(pacing->idle, idle ? signatures->all : "", idle ? CLOUD_HASH_SIZE : 1);
	memcpy(pacing->idle_other, idle ? signatures->other : "", idle ? CLOUD_HASH_SIZE : 1);
}

int cloud_slot_of_path(const char *save_root, const char *path, char *slot)
{
	char directory[1100];
	size_t length;

	size_t i;

	/* the game finds each folder whatever its case (port/linux/src/xbox_files.c) */
	slot_directory(save_root, NULL, directory, sizeof(directory));
	length = strlen(save_root);
	if (strncmp(path, save_root, length) || strncasecmp(path + length, directory + length, strlen(directory) - length))
		return 0;
	length = strlen(directory);
	if (path[length] != '/')
		return 0;
	path += length + 1;
	length = strlen(path);
	while (length && path[length - 1] == '/')
		length--;
	if (length != 12)
		return 0;
	for (i = 0; i < 12; i++)
		slot[i] = (char)toupper((unsigned char)path[i]);
	slot[12] = 0;
	return cloud_slot_id_valid(slot);
}

/* Writes one file through a temporary name in the same directory (a name this engine never lists, and
   clears at the next launch), by the one writer of save files (save_writer.h): to the disk before it takes
   the old file's place, so a launch cut short leaves the old file or the new one. */
static int write_file(const char *directory, const char *name, const uint8_t *data, size_t size)
{
	char temp[1300], path[1300];

	snprintf(temp, sizeof(temp), "%s/%s%s", directory, TEMP_PREFIX, name);
	snprintf(path, sizeof(path), "%s/%s", directory, name);
	return save_writer_replace_with_data(cloud_save_io, temp, path, data, size) == SAVE_WRITER_REPLACED;
}

static int make_slot_directory(const char *save_root, const char *id, char *directory, size_t size)
{
	char path[1100];

	snprintf(path, sizeof(path), "%s/u", save_root);
	mkdir(path, 0755);
	slot_directory(save_root, NULL, path, sizeof(path));
	mkdir(path, 0755);
	slot_directory(save_root, id, directory, size);
	return mkdir(directory, 0755) == 0 || errno == EEXIST;
}

/* The profile file's input extension (port/linux/game/player_input_profile.h, from offset 0x44) is padding to a build
   from before it, which writes zeros there. A profile arriving without one therefore means "no opinion", not
   "defaults": when the file on this device has the extension, it is kept in the copy that is written. */
#define PROFILE_BLOCK_SIZE 512
#define PROFILE_EXTENSION_OFFSET 0x44

static int has_extension(const uint8_t *block)
{
	return block[PROFILE_EXTENSION_OFFSET] == 'V' && block[PROFILE_EXTENSION_OFFSET + 1] == 'I' &&
		block[PROFILE_EXTENSION_OFFSET + 2] == 'N' && block[PROFILE_EXTENSION_OFFSET + 3] == 'P';
}

/* gives a profile arriving without the extension the one of the file in the directory, when that has one */
static void graft_local_extension(const char *directory, struct unit_file *incoming)
{
	char path[1300];
	uint8_t local[PROFILE_BLOCK_SIZE];
	FILE *file;
	size_t count;

	if (strcmp(incoming->name, PROFILE_FILE) || incoming->size != PROFILE_BLOCK_SIZE || has_extension(incoming->data))
		return;
	snprintf(path, sizeof(path), "%s/%s", directory, PROFILE_FILE);
	file = fopen(path, "rb");
	if (!file)
		return;
	count = fread(local, 1, sizeof(local), file);
	fclose(file);
	if (count == PROFILE_BLOCK_SIZE && has_extension(local))
		memcpy(incoming->data + PROFILE_EXTENSION_OFFSET, local + PROFILE_EXTENSION_OFFSET,
			PROFILE_BLOCK_SIZE - PROFILE_EXTENSION_OFFSET);
}

/* Makes the slot's profile files those given: each written whole, SaveMeta.xbx (which makes the
   directory a save the game lists) last, and the profile files that are not among them removed. The saved game
   and the save writer's own files are not profile files: local_read leaves out exactly what this loop does. */
static int local_write_profile(struct cloud_engine *engine, const char *id, const struct unit_files *files)
{
	char directory[1100], path[1300];
	struct dirent *entry;
	DIR *dir;
	int i, pass;

	if (!make_slot_directory(engine->save_root, id, directory, sizeof(directory)))
		return 0;
	for (pass = 0; pass < 2; pass++)
		for (i = 0; i < files->count; i++)
			if ((strcmp(files->files[i].name, META_FILE) == 0) == pass &&
				!write_file(directory, files->files[i].name, files->files[i].data, files->files[i].size))
				return 0;
	dir = opendir(directory);
	while (dir && (entry = readdir(dir)) != NULL)
	{
		if (entry->d_name[0] == '.' || !strcmp(entry->d_name, CHECKPOINT_FILE) || save_writer_owns_file(entry->d_name))
			continue;
		for (i = 0; i < files->count; i++)
			if (!strcmp(files->files[i].name, entry->d_name))
				break;
		if (i == files->count)
		{
			snprintf(path, sizeof(path), "%s/%s", directory, entry->d_name);
			unlink(path);
		}
	}
	if (dir)
		closedir(dir);
	return 1;
}

static int local_remove_slot(struct cloud_engine *engine, const char *id)
{
	char directory[1100], path[1400];
	struct dirent *entry;
	DIR *dir;

	slot_directory(engine->save_root, id, directory, sizeof(directory));
	dir = opendir(directory);
	if (!dir)
		return errno == ENOENT;
	if (engine->config.local_slot_removing)
		engine->config.local_slot_removing(engine->config.context, directory);
	/* SaveMeta.xbx first: without it the directory is no longer a save */
	snprintf(path, sizeof(path), "%s/%s", directory, META_FILE);
	unlink(path);
	while ((entry = readdir(dir)) != NULL)
	{
		if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, ".."))
			continue;
		snprintf(path, sizeof(path), "%s/%s", directory, entry->d_name);
		unlink(path);
	}
	closedir(dir);
	cache_forget(engine, id);
	return rmdir(directory) == 0;
}

/* ---------- the state file */

static void escape_field(const char *text, char *out, size_t size)
{
	size_t used = 0;

	for (; *text && used + 4 < size; text++)
	{
		if ((unsigned char)*text < 0x20 || *text == '%')
			used += (size_t)snprintf(out + used, size - used, "%%%02X", (unsigned char)*text);
		else
			out[used++] = *text;
	}
	out[used] = 0;
}

static void unescape_field(char *text)
{
	char *out = text;

	for (; *text; text++)
	{
		if (*text == '%' && isxdigit((unsigned char)text[1]) && isxdigit((unsigned char)text[2]))
		{
			char hex[3] = { text[1], text[2], 0 };

			*out++ = (char)strtol(hex, NULL, 16);
			text += 2;
		}
		else
			*out++ = *text;
	}
	*out = 0;
}

static void state_save(struct cloud_engine *engine)
{
	char temp[1100], meta[CLOUD_META_SIZE], escaped[CLOUD_META_SIZE * 3];
	FILE *file;
	int i;

	if (!engine->dirty)
		return;
	snprintf(temp, sizeof(temp), "%s.tmp", engine->state_path);
	file = fopen(temp, "w");
	if (!file)
	{
		engine_log(engine, "cannot write %s (errno %d)", temp, errno);
		return;
	}
	fprintf(file, "%s\ndevice\t%s\n", STATE_HEADER, engine->device_id);
	if (engine->account[0])
		fprintf(file, "account\t%s\n", engine->account);
	if (engine->epoch[0])
		fprintf(file, "epoch\t%s\n", engine->epoch);
	if (engine->paused)
		fprintf(file, "paused\t%d\t%s\n", engine->paused, engine->pending_account);
	if (engine->quota_noticed)
		fprintf(file, "quota\t1\n");
	if (engine->newer_noticed)
		fprintf(file, "newer\t1\n");
	for (i = 0; i < engine->base_count; i++)
		fprintf(file, "base\t%s\t%s\t%s\t%s\n", engine->bases[i].unit, engine->bases[i].hash[0] ? engine->bases[i].hash : "-",
			engine->bases[i].tag[0] ? engine->bases[i].tag : "-", engine->bases[i].sent[0] ? engine->bases[i].sent : "-");
	for (i = 0; i < engine->delete_count; i++)
		fprintf(file, "deleted\t%s\t%s\n", engine->deletes[i].slot, engine->deletes[i].hash[0] ? engine->deletes[i].hash : "-");
	for (i = 0; i < engine->key_count; i++)
		fprintf(file, "key\t%s\t%s\n", engine->keys[i].slot, engine->keys[i].key);
	/* (an earlier build leaves this line out when it writes the file) */
	if (!engine->older_bases)
		fprintf(file, "rules\t2\n");
	if (engine->deletes_note[0])
		fprintf(file, "note\t%s\n", engine->deletes_note);
	for (i = 0; i < engine->content_count; i++)
		fprintf(file, "content\t%s\t%s\t%s\n", engine->contents[i].unit, engine->contents[i].record, engine->contents[i].content);
	for (i = 0; i < engine->base_count; i++)
		if (engine->bases[i].unproven)
			fprintf(file, "unproven\t%s\n", engine->bases[i].unit);
	for (i = 0; i < engine->receiving_count; i++)
		fprintf(file, "receiving\t%s\t%s\t%s\n", engine->receiving[i].unit, engine->receiving[i].written, engine->receiving[i].content);
	for (i = 0; i < engine->seen_count; i++)
		fprintf(file, "seen\t%s\t%s\n", engine->seen[i].name, engine->seen[i].hash);
	for (i = 0; i < engine->notice_count; i++)
	{
		const struct cloud_notice *notice = &engine->notices[i];

		fprintf(file, "notice\t%d\t%s\t%d", (int)notice->kind, notice->unit[0] ? notice->unit : "-", notice->kept_local);
		meta[0] = 0; summary_to_meta(&notice->kept, meta); escape_field(meta, escaped, sizeof(escaped));
		fprintf(file, "\t%s", escaped);
		meta[0] = 0; summary_to_meta(&notice->aside, meta); escape_field(meta, escaped, sizeof(escaped));
		fprintf(file, "\t%s\n", escaped);
	}
	/* (a write that failed partway is remembered only by the stream: the last flush can still succeed) */
	if (fflush(file) != 0 || ferror(file) || fsync(fileno(file)) != 0)
	{
		engine_log(engine, "cannot write %s (errno %d)", temp, errno);
		fclose(file);
		unlink(temp);
		return;
	}
	if (fclose(file) != 0 || rename(temp, engine->state_path) != 0)
	{
		engine_log(engine, "cannot write %s (errno %d)", engine->state_path, errno);
		unlink(temp);
		return;
	}
	engine->dirty = 0;
	if (engine->deletes_taken)
	{
		snprintf(temp, sizeof(temp), "%s.deleted.taken", engine->state_path);
		if (unlink(temp) == 0 || errno == ENOENT)
			engine->deletes_note[0] = 0;
		engine->deletes_taken = 0;
	}
}

static int split_fields(char *line, char **fields, int capacity)
{
	int count = 0;

	while (count < capacity)
	{
		fields[count++] = line;
		line = strchr(line, '\t');
		if (!line)
			break;
		*line++ = 0;
	}
	return count;
}

static int base_index(const struct cloud_engine *engine, const char *unit);

static void state_load(struct cloud_engine *engine)
{
	static char line[CLOUD_META_SIZE * 8];
	FILE *file = fopen(engine->state_path, "r");
	char *fields[8];
	int first = 1;

	engine->older_bases = file != NULL;
	while (file && fgets(line, sizeof(line), file))
	{
		int count;

		line[strcspn(line, "\r\n")] = 0;
		if (first)
		{
			first = 0;
			/* a state file of another layout is not read: without bases every unit is compared afresh */
			if (strcmp(line, STATE_HEADER))
				break;
			continue;
		}
		count = split_fields(line, fields, 8);
		if (!strcmp(fields[0], "device") && count == 2 && strlen(fields[1]) == 32)
			copy_text(engine->device_id, sizeof(engine->device_id), fields[1]);
		else if (!strcmp(fields[0], "note") && count == 2)
			copy_text(engine->deletes_note, sizeof(engine->deletes_note), fields[1]);
		else if (!strcmp(fields[0], "account") && count == 2)
			copy_text(engine->account, sizeof(engine->account), fields[1]);
		else if (!strcmp(fields[0], "epoch") && count == 2 && strlen(fields[1]) == 32)
			copy_text(engine->epoch, sizeof(engine->epoch), fields[1]);
		else if (!strcmp(fields[0], "paused") && count == 3)
		{
			engine->paused = atoi(fields[1]);
			copy_text(engine->pending_account, sizeof(engine->pending_account), fields[2]);
			if (engine->paused != CLOUD_STATE_ACCOUNT_CHANGED && engine->paused != CLOUD_STATE_CLOUD_DELETED)
				engine->paused = 0;
		}
		else if (!strcmp(fields[0], "rules") && count == 2)
			engine->older_bases = 0;
		else if (!strcmp(fields[0], "quota"))
			engine->quota_noticed = 1;
		else if (!strcmp(fields[0], "newer"))
			engine->newer_noticed = 1;
		else if (!strcmp(fields[0], "base") && count == 5 && engine->base_count < MAX_BASES)
		{
			char slot[CLOUD_SLOT_ID_SIZE], key[CLOUD_KEY_SIZE];

			if (strlen(fields[1]) < CLOUD_RECORD_NAME_SIZE && unit_parse(fields[1], slot, key) &&
				(strlen(fields[2]) == 64 || !strcmp(fields[2], "-")) && strlen(fields[3]) < CLOUD_TAG_SIZE &&
				(strlen(fields[4]) == 64 || !strcmp(fields[4], "-")))
			{
				memset(&engine->bases[engine->base_count], 0, sizeof(engine->bases[0]));
				copy_text(engine->bases[engine->base_count].unit, CLOUD_RECORD_NAME_SIZE, fields[1]);
				copy_text(engine->bases[engine->base_count].hash, CLOUD_HASH_SIZE, strcmp(fields[2], "-") ? fields[2] : "");
				copy_text(engine->bases[engine->base_count].tag, CLOUD_TAG_SIZE, strcmp(fields[3], "-") ? fields[3] : "");
				copy_text(engine->bases[engine->base_count++].sent, CLOUD_HASH_SIZE, strcmp(fields[4], "-") ? fields[4] : "");
			}
		}
		else if (!strcmp(fields[0], "unproven") && count == 2)
		{
			int index = base_index(engine, fields[1]);

			if (index >= 0)
				engine->bases[index].unproven = 1;
		}
		else if (!strcmp(fields[0], "deleted") && count == 3 && engine->delete_count < CLOUD_MAX_SLOTS &&
			strlen(fields[1]) == 12 && cloud_slot_id_valid(fields[1]))
		{
			copy_text(engine->deletes[engine->delete_count].slot, CLOUD_SLOT_ID_SIZE, fields[1]);
			copy_text(engine->deletes[engine->delete_count++].hash, CLOUD_HASH_SIZE, strlen(fields[2]) == 64 ? fields[2] : "");
		}
		else if (!strcmp(fields[0], "key") && count == 3 && engine->key_count < CLOUD_MAX_SLOTS && strlen(fields[1]) == 12 &&
			cloud_slot_id_valid(fields[1]) && strlen(fields[2]) == 12 && key_valid(fields[2]))
		{
			copy_text(engine->keys[engine->key_count].slot, CLOUD_SLOT_ID_SIZE, fields[1]);
			copy_text(engine->keys[engine->key_count++].key, CLOUD_KEY_SIZE, fields[2]);
		}
		else if (!strcmp(fields[0], "content") && count == 4 && engine->content_count < CLOUD_MAX_SLOTS &&
			strlen(fields[1]) < CLOUD_RECORD_NAME_SIZE && strlen(fields[2]) == 64 && strlen(fields[3]) == 64)
		{
			copy_text(engine->contents[engine->content_count].unit, CLOUD_RECORD_NAME_SIZE, fields[1]);
			copy_text(engine->contents[engine->content_count].record, CLOUD_HASH_SIZE, fields[2]);
			copy_text(engine->contents[engine->content_count++].content, CLOUD_HASH_SIZE, fields[3]);
		}
		else if (!strcmp(fields[0], "receiving") && count == 4 && engine->receiving_count < MAX_BASES &&
			strlen(fields[1]) < CLOUD_RECORD_NAME_SIZE && strlen(fields[2]) == 64 && strlen(fields[3]) == 64)
		{
			copy_text(engine->receiving[engine->receiving_count].unit, CLOUD_RECORD_NAME_SIZE, fields[1]);
			copy_text(engine->receiving[engine->receiving_count].written, CLOUD_HASH_SIZE, fields[2]);
			copy_text(engine->receiving[engine->receiving_count++].content, CLOUD_HASH_SIZE, fields[3]);
		}
		else if (!strcmp(fields[0], "seen") && count == 3 && engine->seen_count < MAX_BASES &&
			strlen(fields[1]) < CLOUD_RECORD_NAME_SIZE && strlen(fields[2]) == 64)
		{
			memset(&engine->seen[engine->seen_count], 0, sizeof(engine->seen[0]));
			copy_text(engine->seen[engine->seen_count].name, CLOUD_RECORD_NAME_SIZE, fields[1]);
			copy_text(engine->seen[engine->seen_count++].hash, CLOUD_HASH_SIZE, fields[2]);
		}
		else if (!strcmp(fields[0], "notice") && count == 6 && engine->notice_count < MAX_NOTICES)
		{
			struct cloud_notice *notice = &engine->notices[engine->notice_count];

			memset(notice, 0, sizeof(*notice));
			notice->kind = (enum cloud_notice_kind)atoi(fields[1]);
			if (notice->kind < CLOUD_NOTICE_CONFLICT || notice->kind > CLOUD_NOTICE_RESTORE_INCOMPLETE)
				continue;
			if (strcmp(fields[2], "-") && strlen(fields[2]) < CLOUD_RECORD_NAME_SIZE)
				copy_text(notice->unit, sizeof(notice->unit), fields[2]);
			notice->kept_local = atoi(fields[3]);
			unescape_field(fields[4]); summary_from_meta(fields[4], &notice->kept);
			unescape_field(fields[5]); summary_from_meta(fields[5], &notice->aside);
			engine->notice_count++;
		}
	}
	if (file)
		fclose(file);
	if (!engine->device_id[0])
	{
		uint8_t bytes[16] = { 0 };

		if (engine->config.random)
			engine->config.random(engine->config.context, bytes, sizeof(bytes));
		hex_of(bytes, 16, engine->device_id);
		engine->dirty = 1;
	}
}

static int base_index(const struct cloud_engine *engine, const char *unit)
{
	int i;

	for (i = 0; i < engine->base_count; i++)
		if (!strcmp(engine->bases[i].unit, unit))
			return i;
	return -1;
}

static const char *base_hash(const struct cloud_engine *engine, const char *unit)
{
	int index = base_index(engine, unit);

	return index < 0 ? "" : engine->bases[index].hash;
}

static void base_set(struct cloud_engine *engine, const char *unit, const char *hash, const char *tag)
{
	int index = base_index(engine, unit);

	if (index >= 0 && !strcmp(engine->bases[index].hash, hash) && !strcmp(engine->bases[index].tag, tag) &&
		!engine->bases[index].sent[0] && !engine->bases[index].unproven)
		return;
	if (index < 0)
	{
		if (engine->base_count == MAX_BASES)
			return;
		index = engine->base_count++;
		memset(&engine->bases[index], 0, sizeof(engine->bases[0]));
		copy_text(engine->bases[index].unit, CLOUD_RECORD_NAME_SIZE, unit);
	}
	copy_text(engine->bases[index].hash, CLOUD_HASH_SIZE, hash);
	copy_text(engine->bases[index].tag, CLOUD_TAG_SIZE, tag);
	engine->bases[index].sent[0] = 0;
	engine->bases[index].unproven = 0;
	engine->dirty = 1;
}

static void state_save(struct cloud_engine *engine);

/* Written to the state file before an upload begins. If the reply is lost, or the app ends first,
   the next pass finds the cloud holding this hash and knows the version there is this device's own. */
static void base_sending(struct cloud_engine *engine, const char *unit, const char *hash)
{
	int index = base_index(engine, unit);

	if (index < 0)
	{
		if (engine->base_count == MAX_BASES)
			return;
		index = engine->base_count++;
		memset(&engine->bases[index], 0, sizeof(engine->bases[0]));
		copy_text(engine->bases[index].unit, CLOUD_RECORD_NAME_SIZE, unit);
	}
	copy_text(engine->bases[index].sent, CLOUD_HASH_SIZE, hash);
	engine->dirty = 1;
	state_save(engine);
}

static void base_drop(struct cloud_engine *engine, const char *unit)
{
	int index = base_index(engine, unit);

	if (index < 0)
		return;
	if (engine->bases[index].sent[0])
	{
		/* an upload may still be on its way: only the common version is forgotten */
		if (engine->bases[index].hash[0])
			engine->dirty = 1;
		engine->bases[index].hash[0] = engine->bases[index].tag[0] = 0;
		engine->bases[index].unproven = 0;
		return;
	}
	engine->bases[index] = engine->bases[--engine->base_count];
	engine->dirty = 1;
}

/* forgets what this device had in common with the cloud, and which zone that was in */
static void bases_forget(struct cloud_engine *engine)
{
	if (engine->base_count || engine->delete_count || engine->seen_count || engine->receiving_count || engine->epoch[0])
		engine->dirty = 1;
	engine->epoch[0] = 0;
	engine->base_count = 0;
	engine->delete_count = 0;
	engine->seen_count = 0;
	engine->receiving_count = 0;
}

static void receiving_drop(struct cloud_engine *engine, const char *unit)
{
	int i;

	for (i = 0; i < engine->receiving_count; i++)
		if (!strcmp(engine->receiving[i].unit, unit))
		{
			engine->receiving[i] = engine->receiving[--engine->receiving_count];
			engine->dirty = 1;
			return;
		}
}

/* 1 when the state file has it: without that the files must not change */
static int receiving_begin(struct cloud_engine *engine, const char *unit, const char *written, const char *content)
{
	int i;

	receiving_drop(engine, unit);
	if (engine->receiving_count == MAX_BASES)
		return 0;
	i = engine->receiving_count++;
	copy_text(engine->receiving[i].unit, CLOUD_RECORD_NAME_SIZE, unit);
	copy_text(engine->receiving[i].written, CLOUD_HASH_SIZE, written);
	copy_text(engine->receiving[i].content, CLOUD_HASH_SIZE, content);
	engine->dirty = 1;
	state_save(engine);
	return !engine->dirty;
}

/* a download that an earlier run began: the unit's files are what it wrote, and so in step, or they are not */
static void receiving_settle(struct cloud_engine *engine, const char *unit, const char *hash)
{
	int i;

	for (i = 0; i < engine->receiving_count; i++)
		if (!strcmp(engine->receiving[i].unit, unit))
		{
			if (!strcmp(engine->receiving[i].written, hash))
				base_set(engine, unit, engine->receiving[i].content, "");
			receiving_drop(engine, unit);
			return;
		}
}

static int delete_index(const struct cloud_engine *engine, const char *slot)
{
	int i;

	for (i = 0; i < engine->delete_count; i++)
		if (!strcmp(engine->deletes[i].slot, slot))
			return i;
	return -1;
}

static void delete_drop(struct cloud_engine *engine, const char *slot)
{
	int index = delete_index(engine, slot);

	if (index < 0)
		return;
	engine->deletes[index] = engine->deletes[--engine->delete_count];
	engine->dirty = 1;
}

static const char *key_of(const struct cloud_engine *engine, const char *slot)
{
	int i;

	for (i = 0; i < engine->key_count; i++)
		if (!strcmp(engine->keys[i].slot, slot))
			return engine->keys[i].key;
	return "";
}

static void key_set(struct cloud_engine *engine, const char *slot, const char *key)
{
	int i;

	for (i = 0; i < engine->key_count; i++)
		if (!strcmp(engine->keys[i].slot, slot))
			break;
	if (i < engine->key_count && !strcmp(engine->keys[i].key, key))
		return;
	if (i == engine->key_count)
	{
		if (engine->key_count == CLOUD_MAX_SLOTS)
			return;
		copy_text(engine->keys[engine->key_count++].slot, CLOUD_SLOT_ID_SIZE, slot);
	}
	copy_text(engine->keys[i].key, CLOUD_KEY_SIZE, key);
	engine->dirty = 1;
}

static const char *content_known(const struct cloud_engine *engine, const struct cloud_record *record)
{
	int i;

	for (i = 0; i < engine->content_count; i++)
		if (!strcmp(engine->contents[i].unit, record->unit) && !strcmp(engine->contents[i].record, record->hash))
			return engine->contents[i].content;
	return NULL;
}

/* what a record holds as this build counts a unit's files; the record's own hash when nothing else is known */
static const char *content_of(const struct cloud_engine *engine, const struct cloud_record *record)
{
	const char *known = content_known(engine, record);

	return known ? known : record->hash;
}

static void content_set(struct cloud_engine *engine, const struct cloud_record *record, const char *content)
{
	int i;

	if (strncmp(record->unit, "slot-", 5))
		return;
	for (i = 0; i < engine->content_count; i++)
		if (!strcmp(engine->contents[i].unit, record->unit))
			break;
	if (i == CLOUD_MAX_SLOTS)
	{
		/* full: the one learned first makes room */
		memmove(engine->contents, engine->contents + 1, sizeof(engine->contents[0]) * (CLOUD_MAX_SLOTS - 1));
		i = --engine->content_count;
	}
	if (i == engine->content_count)
		engine->content_count++;
	else if (!strcmp(engine->contents[i].record, record->hash) && !strcmp(engine->contents[i].content, content))
		return;
	copy_text(engine->contents[i].unit, CLOUD_RECORD_NAME_SIZE, record->unit);
	copy_text(engine->contents[i].record, CLOUD_HASH_SIZE, record->hash);
	copy_text(engine->contents[i].content, CLOUD_HASH_SIZE, content);
	engine->dirty = 1;
}

static void notice_add(struct cloud_engine *engine, const struct cloud_notice *notice)
{
	int i;

	for (i = 0; i < engine->notice_count; i++)
		if (engine->notices[i].kind == notice->kind && !strcmp(engine->notices[i].unit, notice->unit))
		{
			engine->notices[i] = *notice;
			engine->dirty = 1;
			return;
		}
	if (engine->notice_count == MAX_NOTICES)
	{
		memmove(engine->notices, engine->notices + 1, sizeof(engine->notices[0]) * (MAX_NOTICES - 1));
		engine->notice_count--;
	}
	engine->notices[engine->notice_count++] = *notice;
	engine->dirty = 1;
}

static void notice_simple(struct cloud_engine *engine, enum cloud_notice_kind kind)
{
	struct cloud_notice notice;

	memset(&notice, 0, sizeof(notice));
	notice.kind = kind;
	notice_add(engine, &notice);
}

/* A paused engine waits for an answer, so the question must be there to be answered: it is asked again at every launch,
   however the last one ended (dismissed, answered with "off" and then turned on again, or the app ended under it). */
static void question_ask(struct cloud_engine *engine)
{
	enum cloud_notice_kind kind = engine->paused == CLOUD_STATE_ACCOUNT_CHANGED ? CLOUD_NOTICE_ACCOUNT_CHANGED :
		CLOUD_NOTICE_CLOUD_DELETED;
	int i;

	for (i = 0; i < engine->notice_count; i++)
		if (engine->notices[i].kind == kind)
			return;
	if (engine->paused)
		notice_simple(engine, kind);
}

static void question_drop(struct cloud_engine *engine)
{
	int i;

	for (i = 0; i < engine->notice_count; i++)
		if (engine->notices[i].kind == CLOUD_NOTICE_ACCOUNT_CHANGED || engine->notices[i].kind == CLOUD_NOTICE_CLOUD_DELETED)
		{
			memmove(engine->notices + i, engine->notices + i + 1, sizeof(engine->notices[0]) * (size_t)(engine->notice_count - i - 1));
			engine->notice_count--;
			engine->dirty = 1;
			i--;
		}
}

int cloud_engine_notice(const struct cloud_engine *engine, struct cloud_notice *notice)
{
	if (!engine->notice_count)
		return 0;
	*notice = engine->notices[0];
	return 1;
}

void cloud_engine_notice_done(struct cloud_engine *engine)
{
	if (!engine->notice_count)
		return;
	memmove(engine->notices, engine->notices + 1, sizeof(engine->notices[0]) * (size_t)(engine->notice_count - 1));
	engine->notice_count--;
	engine->dirty = 1;
	state_save(engine);
}

/* ---------- records */

static struct cloud_record *record_find(struct cloud_engine *engine, const char *name)
{
	int i;

	for (i = 0; i < engine->record_count; i++)
		if (!strcmp(engine->records[i].name, name))
			return &engine->records[i];
	return NULL;
}

/* keeps the list as the cloud is after a save or a fetch of ours */
static void record_put(struct cloud_engine *engine, const struct cloud_record *record)
{
	struct cloud_record *found = record_find(engine, record->name);
	struct cloud_record *grown;

	if (found)
	{
		*found = *record;
		return;
	}
	grown = realloc(engine->records, sizeof(*grown) * (size_t)(engine->record_count + 1));
	if (!grown)
		return;
	engine->records = grown;
	engine->records[engine->record_count++] = *record;
}

static void record_forget(struct cloud_engine *engine, const char *name)
{
	struct cloud_record *found = record_find(engine, name);

	if (found)
		*found = engine->records[--engine->record_count];
}

/* the record as the cloud has it now, after a save of ours found another version there */
static void record_refresh(struct cloud_engine *engine, const char *name)
{
	struct cloud_record fetched;
	uint8_t *payload = NULL;
	size_t size = 0;
	enum cloud_status status = engine->store.fetch(engine->store.context, name, &fetched, &payload, &size);

	free(payload);
	if (status == CLOUD_OK)
		record_put(engine, &fetched);
	else if (status == CLOUD_NOT_FOUND)
		record_forget(engine, name);
}

static int record_deleted(const struct cloud_record *record)
{
	char state[16];

	return cloud_meta_get(record->meta, "state", state, sizeof(state)) && !strcmp(state, "deleted");
}

/* every record that is written says who may read it: in a marked zone no build that does not know the marker */
static void record_stamp(const struct cloud_engine *engine, struct cloud_record *record)
{
	if (record->min_format < engine->zone_format)
		record->min_format = engine->zone_format;
	if (record->format < record->min_format)
		record->format = record->min_format;
}

/* a record this build may not touch: written in a layout it does not know, or not a well-formed one */
static int record_usable(const struct cloud_record *record)
{
	char slot[CLOUD_SLOT_ID_SIZE], key[CLOUD_KEY_SIZE];

	return record->min_format <= CLOUD_FORMAT && unit_parse(record->unit, slot, key) && strlen(record->hash) == 64;
}

/* what the store's answer means for the pass; 1 when the call succeeded */
static int store_ok(struct cloud_engine *engine, enum cloud_status status, const char *what, const char *name)
{
	switch (status)
	{
	case CLOUD_OK:
		return 1;
	case CLOUD_QUOTA:
		engine->quota = 1;
		break;
	case CLOUD_FAILED:
		engine->failed = 1;
		break;
	default:
		engine->pending = 1;
		break;
	}
	engine_log(engine, "%s %s: %s", what, name,
		status == CLOUD_QUOTA ? "the iCloud storage is full" : status == CLOUD_CHANGED ? "the cloud's version changed meanwhile" :
		status == CLOUD_RETRY ? "not reachable now, will retry" : status == CLOUD_NOT_FOUND ? "not found" : "failed");
	return 0;
}

static void record_fill(struct cloud_engine *engine, struct cloud_record *record, const char *name, const char *unit,
	const char *hash, const struct cloud_summary *summary)
{
	memset(record, 0, sizeof(*record));
	copy_text(record->name, sizeof(record->name), name);
	copy_text(record->unit, sizeof(record->unit), unit);
	record->copy = strcmp(name, unit) != 0;
	record->format = CLOUD_FORMAT;
	record->min_format = CLOUD_MIN_FORMAT;
	record_stamp(engine, record);
	copy_text(record->hash, sizeof(record->hash), hash);
	meta_add(record->meta, "state", "live");
	summary_to_meta(summary, record->meta);
	meta_add(record->meta, "deviceID", engine->device_id);
	meta_add(record->meta, "platform", engine->platform);
	meta_add(record->meta, "app", engine->app);
	meta_add(record->meta, "image", engine->image);
	meta_add_number(record->meta, "net", engine->config.network_version);
	meta_add_number(record->meta, "savedGameVersion", engine->config.saved_game_version);
	/* What tells a profile's record from an earlier build's, which may hold the save writer's files. Last, so that where
	   there is no room it is this that is left out: the record is then looked into, and nothing else is missing. */
	meta_add(record->meta, "writersFiles", "0");
}

static void copy_name(const char *unit, const char *hash, char *name, size_t size)
{
	char slot[CLOUD_SLOT_ID_SIZE] = "", key[CLOUD_KEY_SIZE] = "";

	unit_parse(unit, slot, key);
	snprintf(name, size, "copy-%s-%s-%.16s", slot, key[0] ? key : "profile", hash);
}

/* ---------- one unit against the cloud */

struct unit
{
	char name[CLOUD_RECORD_NAME_SIZE];
	const struct local_slot *slot;
	int saved_game;                    /* the slot's saved game, not its profile */
	int local;                         /* present on disk */
	const char *hash;
	const struct cloud_summary *summary;
};

static int unit_pack(struct cloud_engine *engine, const struct unit *unit, uint8_t **payload, size_t *size)
{
	struct unit_files one = { .count = 1 };
	int packed;

	if (!unit->saved_game)
		return payload_pack(&unit->slot->profile, payload, size);
	copy_text(one.files[0].name, CLOUD_NAME_SIZE, CHECKPOINT_FILE);
	one.files[0].data = saved_game_bytes(engine, unit->slot, &one.files[0].size);
	if (!one.files[0].data)
		return 0;
	packed = payload_pack(&one, payload, size);
	free(one.files[0].data);
	return packed;
}

/* Marks a record as set aside now. Copies are ordered by "copied", and a clock may be set back or stand behind another
   device's: a copy made now comes after every copy of its unit in this pass's list, whatever the clock says. A copy of a
   conflict also says which device has the player's answer to come (see copy_awaited). */
static void copy_stamp(const struct cloud_engine *engine, struct cloud_record *copy, const char *reason)
{
	long long when = engine->config.now(engine->config.context);
	char text[32];
	int i;

	for (i = 0; i < engine->record_count; i++)
		if (engine->records[i].copy && !strcmp(engine->records[i].unit, copy->unit) &&
			meta_number(engine->records[i].meta, "copied") >= when)
			when = meta_number(engine->records[i].meta, "copied") + 1;
	snprintf(text, sizeof(text), "%lld", when);
	meta_set(copy->meta, "copied", text);
	if (reason)
	{
		meta_set(copy->meta, "reason", reason);
		meta_set(copy->meta, "asideBy", strcmp(reason, "conflict") ? "" : engine->device_id);
	}
}

/* Stores the unit's local version under name. expected_tag as the store's save. */
static enum cloud_status unit_save(struct cloud_engine *engine, const struct unit *unit, const char *name,
	const char *expected_tag, const char *reason)
{
	struct cloud_record record;
	uint8_t *payload = NULL;
	size_t size = 0;
	enum cloud_status status;

	if (!unit_pack(engine, unit, &payload, &size))
	{
		engine_log(engine, "%s changed while it was read; it is looked at again later", unit->name);
		return CLOUD_RETRY;
	}
	record_fill(engine, &record, name, unit->name, unit->hash, unit->summary);
	if (reason)
		copy_stamp(engine, &record, reason);
	status = engine->store.save(engine->store.context, &record, payload, size, expected_tag, record.tag, sizeof(record.tag));
	free(payload);
	if (status == CLOUD_OK)
	{
		record_put(engine, &record);
		engine_log(engine, "uploaded %s (%zu bytes)%s%s", name, size, reason ? " as a copy: " : "", reason ? reason : "");
	}
	return status;
}

static enum cloud_status unit_upload(struct cloud_engine *engine, const struct unit *unit, const char *expected_tag)
{
	enum cloud_status status;

	base_sending(engine, unit->name, unit->hash);
	status = unit_save(engine, unit, unit->name, expected_tag, NULL);

	if (status == CLOUD_OK)
	{
		content_set(engine, record_find(engine, unit->name), unit->hash);
		base_set(engine, unit->name, unit->hash, record_find(engine, unit->name)->tag);
		engine->uploaded = 1;
	}
	return status;
}

/* Whether a copy was set aside without a word, as this device took the cloud's version over its own. A copy that does
   not say why it was set aside is not one. */
static int copy_is_update(const struct cloud_record *copy)
{
	char reason[32];

	return cloud_meta_get(copy->meta, "reason", reason, sizeof(reason)) && !strcmp(reason, "update");
}

/* A copy that is there already is set aside once more: it is the newest again, for "Use the other one" and for how many
   are kept. That is all that is lost when it cannot be said now. One set aside without a word takes the new reason,
   and is then kept as long as any other; no copy becomes one of those. */
static enum cloud_status copy_again(struct cloud_engine *engine, const char *name, const char *reason)
{
	const struct cloud_record *held;
	struct cloud_record copy;

	record_refresh(engine, name);
	held = record_find(engine, name);
	if (!held)
		return CLOUD_RETRY;
	copy = *held;
	copy_stamp(engine, &copy, !strcmp(reason, "conflict") || copy_is_update(held) ? reason : NULL);
	if (engine->store.save(engine->store.context, &copy, NULL, 0, held->tag, copy.tag, sizeof(copy.tag)) != CLOUD_OK)
		copy_text(copy.tag, sizeof(copy.tag), held->tag);
	/* (this pass counts it as the newest even so, and does not remove it) */
	record_put(engine, &copy);
	return CLOUD_OK;
}

/* The unit's local version as a set-aside copy. Whether a copy of those bytes exists is for the store to say when the
   local files are replaced next: another device may have restored the one in this pass's list, and removed it. */
static enum cloud_status unit_copy_local(struct cloud_engine *engine, const struct unit *unit, const char *reason)
{
	char name[CLOUD_RECORD_NAME_SIZE];
	enum cloud_status status;

	copy_name(unit->name, unit->hash, name, sizeof(name));
	if (!engine->launch && record_find(engine, name))
		return CLOUD_OK;
	status = unit_save(engine, unit, name, "", reason);
	return status == CLOUD_CHANGED ? copy_again(engine, name, reason) : status;
}

/* The cloud's current record as a set-aside copy, whatever this pass's list says of one (as above). */
static enum cloud_status unit_copy_cloud(struct cloud_engine *engine, const struct cloud_record *record, const char *reason)
{
	/* (the list the record may be in moves when a record is added to it) */
	const struct cloud_record held = *record, *current = &held;
	struct cloud_record fetched, copy;
	uint8_t *payload = NULL;
	size_t size = 0;
	enum cloud_status status;

	status = engine->store.fetch(engine->store.context, current->name, &fetched, &payload, &size);
	if (status != CLOUD_OK)
		return status;
	if (strcmp(fetched.hash, current->hash) || strcmp(fetched.tag, current->tag))
	{
		free(payload);
		record_put(engine, &fetched);
		return CLOUD_CHANGED;
	}
	copy = fetched;
	copy_name(current->unit, current->hash, copy.name, sizeof(copy.name));
	copy.copy = 1;
	copy.tag[0] = 0;
	record_stamp(engine, &copy);
	meta_set(copy.meta, "state", "live");
	copy_stamp(engine, &copy, reason);
	status = engine->store.save(engine->store.context, &copy, payload, size, "", copy.tag, sizeof(copy.tag));
	free(payload);
	if (status == CLOUD_CHANGED)
		return copy_again(engine, copy.name, reason);
	if (status == CLOUD_OK)
	{
		record_put(engine, &copy);
		engine_log(engine, "kept the cloud's %s as %s: %s", current->name, copy.name, reason);
	}
	return status;
}

/* Learns what a profile's record holds without the save writer's own files, when it is not the version hash
   (what this device has or had) and was not looked into before. A payload that cannot be read is what its
   record says it is. */
static enum cloud_status record_look_into(struct cloud_engine *engine, const struct cloud_record *record, const char *hash)
{
	const struct cloud_record held = *record;
	struct cloud_record fetched;
	struct unit_files files;
	uint8_t *payload = NULL;
	size_t size = 0;
	char content[CLOUD_HASH_SIZE], writers[8];
	enum cloud_status status;

	if (strncmp(held.unit, "slot-", 5) || !strcmp(held.hash, hash) || content_known(engine, &held) ||
		(cloud_meta_get(held.meta, "writersFiles", writers, sizeof(writers)) && !strcmp(writers, "0")))
		return CLOUD_OK;
	status = engine->store.fetch(engine->store.context, held.name, &fetched, &payload, &size);
	if (status != CLOUD_OK)
		return status;
	if (strcmp(fetched.hash, held.hash) || strcmp(fetched.tag, held.tag))
	{
		free(payload);
		record_put(engine, &fetched);
		return CLOUD_CHANGED;
	}
	copy_text(content, sizeof(content), held.hash);
	if (payload_unpack(payload, size, held.hash, &files))
	{
		files_drop_writers_own(&files, content);
		files_free(&files);
	}
	free(payload);
	content_set(engine, &held, content);
	return CLOUD_OK;
}

/* Fetches a record and makes its payload the unit's local files. The local files change only
   between local_write_begin and _end, and only when the payload is whole. */
static enum cloud_status unit_download(struct cloud_engine *engine, const char *slot, int saved_game,
	const struct cloud_record *record)
{
	struct cloud_record fetched;
	struct unit_files files;
	uint8_t *payload = NULL;
	size_t size = 0;
	enum cloud_status status = engine->store.fetch(engine->store.context, record->name, &fetched, &payload, &size);
	char directory[1100], content[CLOUD_HASH_SIZE], hash[CLOUD_HASH_SIZE];
	int i, written = 0;

	if (status != CLOUD_OK)
		return status;
	if (strcmp(fetched.hash, record->hash) || strcmp(fetched.tag, record->tag))
	{
		free(payload);
		record_put(engine, &fetched);
		return CLOUD_CHANGED;
	}
	if (!payload_unpack(payload, size, record->hash, &files))
	{
		free(payload);
		engine_log(engine, "%s is damaged in the cloud; the local files stay as they are", record->name);
		return CLOUD_NOT_FOUND;
	}
	free(payload);
	files_drop_writers_own(&files, content);
	{
		/* the payload must be what the record's name says: one valid saved game of this build's size,
		   or a profile's files with its name file and without a saved game */
		int good, has_meta = 0;

		if (saved_game)
			good = files.count == 1 && !strcmp(files.files[0].name, CHECKPOINT_FILE) &&
				cloud_checkpoint_check(files.files[0].data, files.files[0].size) == 1 &&
				(!engine->config.state_size || (long long)files.files[0].size == engine->config.state_size);
		else
		{
			good = 1;
			for (i = 0; i < files.count; i++)
			{
				good &= strcmp(files.files[i].name, CHECKPOINT_FILE) != 0;
				has_meta |= !strcmp(files.files[i].name, META_FILE);
			}
			good &= has_meta;
		}
		if (!good)
		{
			files_free(&files);
			engine_log(engine, "%s does not hold what its name says; the local files stay as they are", record->name);
			return CLOUD_NOT_FOUND;
		}
	}
	slot_directory(engine->save_root, slot, directory, sizeof(directory));
	for (i = 0; !saved_game && i < files.count; i++)
		graft_local_extension(directory, &files.files[i]);
	files_hash(&files, hash);
	if (!receiving_begin(engine, record->unit, hash, content))
	{
		files_free(&files);
		engine_log(engine, "the bookkeeping cannot be written, so %s is not downloaded now", record->name);
		return CLOUD_RETRY;
	}
	if (!engine->config.local_write_begin(engine->config.context))
	{
		files_free(&files);
		receiving_drop(engine, record->unit);
		return CLOUD_RETRY;
	}
	if (saved_game)
	{
		written = write_file(directory, CHECKPOINT_FILE, files.files[0].data, files.files[0].size);
		cache_forget(engine, slot);
	}
	else
		written = local_write_profile(engine, slot, &files);
	engine->config.local_write_end(engine->config.context);
	files_free(&files);
	if (!written)
	{
		engine_log(engine, "could not write %s to this device (errno %d)", record->name, errno);
		return CLOUD_RETRY;
	}
	content_set(engine, record, content);
	base_set(engine, record->unit, content, record->tag);
	receiving_drop(engine, record->unit);
	engine_log(engine, "downloaded %s to this device", record->name);
	return CLOUD_OK;
}

static void conflict_notice(struct cloud_engine *engine, const struct unit *unit, const struct cloud_summary *cloud,
	int kept_local)
{
	struct cloud_notice notice;

	memset(&notice, 0, sizeof(notice));
	notice.kind = CLOUD_NOTICE_CONFLICT;
	copy_text(notice.unit, sizeof(notice.unit), unit->name);
	notice.kept_local = kept_local;
	notice.kept = kept_local ? *unit->summary : *cloud;
	notice.aside = kept_local ? *cloud : *unit->summary;
	if (!notice.kept.player[0])
		copy_text(notice.kept.player, sizeof(notice.kept.player), notice.aside.player);
	notice_add(engine, &notice);
}

static enum cloud_status saved_games_mark(struct cloud_engine *engine, const char *slot, const char *state);

/* The rule table for one unit. removable: whether a deleted cloud record may take the local unit
   with it: a saved game, only when the device that deleted it knew this version; a profile, and so its
   whole slot, only when that is so of its saved game. (A saved game goes alone when its profile was
   deleted and made again under the same name.) */
static void unit_sync(struct cloud_engine *engine, struct unit *unit, int removable)
{
	char slot[CLOUD_SLOT_ID_SIZE], key[CLOUD_KEY_SIZE];
	int attempt;

	unit_parse(unit->name, slot, key);
	receiving_settle(engine, unit->name, unit->local ? unit->hash : "");
	for (attempt = 0; attempt < 3; attempt++)
	{
		struct cloud_record *found = record_find(engine, unit->name), cloud;
		const char *base;
		char held[CLOUD_HASH_SIZE];       /* what the cloud's record holds, without the save writer's own files */
		struct cloud_summary cloud_summary;
		enum cloud_status status;
		char by[64];
		int deleted, verdict, unproven;

		if (found && !record_usable(found))
		{
			engine->newer = 1;
			return;
		}
		{
			int sending = base_index(engine, unit->name);

			/* an upload of ours whose reply never came did arrive */
			if (found && sending >= 0 && engine->bases[sending].sent[0] && !strcmp(engine->bases[sending].sent, found->hash) &&
				!record_deleted(found))
				base_set(engine, unit->name, found->hash, found->tag);
			base = base_hash(engine, unit->name);
			sending = base_index(engine, unit->name);
			unproven = sending >= 0 && engine->bases[sending].unproven;
		}
		if (!found)
		{
			if (!unit->local)
			{
				base_drop(engine, unit->name);
				return;
			}
			/* the cloud has none: this device's version goes up */
			status = unit_upload(engine, unit, "");
			if (status == CLOUD_CHANGED)
			{
				record_refresh(engine, unit->name);
				continue;
			}
			store_ok(engine, status, "uploading", unit->name);
			return;
		}
		cloud = *found;
		deleted = record_deleted(&cloud);
		if (!unit->local)
		{
			if (deleted)
			{
				base_drop(engine, unit->name);
				return;
			}
			/* a new device, a purge, or a saved game this device has none of: restore */
			if (!engine->launch)
			{
				engine->pending = 1;
				return;
			}
			status = unit_download(engine, slot, unit->saved_game, &cloud);
			if (status == CLOUD_CHANGED)
			{
				record_refresh(engine, unit->name);
				continue;
			}
			store_ok(engine, status, "restoring", unit->name);
			return;
		}
		status = record_look_into(engine, &cloud, unit->hash);
		if (status == CLOUD_CHANGED)
			continue;
		/* (one that cannot be fetched at all is what its record says; nothing of that is remembered) */
		if (status != CLOUD_OK && status != CLOUD_FAILED && status != CLOUD_NOT_FOUND)
		{
			store_ok(engine, status, "looking into", unit->name);
			return;
		}
		copy_text(held, sizeof(held), content_of(engine, &cloud));
		/* a base that is the record's own hash is in step with what the record holds */
		if (!strcmp(base, cloud.hash))
			base = held;
		if (!deleted && !strcmp(unit->hash, held))
		{
			if (status == CLOUD_OK)
				content_set(engine, &cloud, held);
			base_set(engine, unit->name, held, cloud.tag);
			return;
		}
		if (deleted)
		{
			if (removable && (!strcmp(unit->hash, base) || !strcmp(unit->hash, held)))
			{
				/* deleted elsewhere, and not played here since */
				if (engine->launch && unproven && strcmp(unit->hash, held) &&
					!store_ok(engine, unit_copy_local(engine, unit, "update"), "setting aside", unit->name))
					return;
				if (!engine->launch || !engine->config.local_write_begin(engine->config.context))
				{
					engine->pending = 1;
					return;
				}
				if (unit->saved_game)
				{
					char directory[1100], path[1200];

					slot_directory(engine->save_root, slot, directory, sizeof(directory));
					snprintf(path, sizeof(path), "%s/%s", directory, CHECKPOINT_FILE);
					cache_forget(engine, slot);
					if (unlink(path) == 0)
						engine_log(engine, "removed %s's saved game from this device: its profile was deleted on another", slot);
				}
				else if (local_remove_slot(engine, slot))
					engine_log(engine, "removed %s from this device: it was deleted on another", slot);
				engine->config.local_write_end(engine->config.context);
				base_drop(engine, unit->name);
				return;
			}
			/* this device has something the deleted version is not, or a saved game its deletion did not know of:
			   it comes back with its saved games, and the deleted version, when it is another, is kept */
			status = strcmp(unit->hash, cloud.hash) ? unit_copy_cloud(engine, &cloud, "deleted") : CLOUD_OK;
			if (status == CLOUD_OK)
				status = unit_upload(engine, unit, cloud.tag);
			if (status == CLOUD_CHANGED)
			{
				record_refresh(engine, unit->name);
				continue;
			}
			/* (not where the profile was deleted here and made again: the new one has no saved game yet) */
			cloud_meta_get(cloud.meta, "markedBy", by, sizeof(by));
			if (store_ok(engine, status, "uploading", unit->name) && !unit->saved_game && strcmp(by, engine->device_id))
				saved_games_mark(engine, slot, "live");
			return;
		}
		summary_from_meta(cloud.meta, &cloud_summary);
		verdict = cloud_summary_compare(unit->summary, &cloud_summary);
		if (base[0] && !strcmp(unit->hash, base) && !(unproven && verdict > 0))
		{
			/* the cloud moved on and this device did not */
			if (!engine->launch)
			{
				engine->pending = 1;
				return;
			}
			/* (as far as can be told: where the base proves nothing, this version is kept as well, without a word,
			   since all but always it is only the older one. The same for a version of a build that cannot read what
			   this one writes, and may have written over it without keeping it: unless that version is further along) */
			if ((unproven || (cloud.min_format < engine->zone_format && verdict >= 0)) &&
				!store_ok(engine, unit_copy_local(engine, unit, "update"), "setting aside", unit->name))
				return;
			status = unit_download(engine, slot, unit->saved_game, &cloud);
			if (status == CLOUD_CHANGED)
			{
				record_refresh(engine, unit->name);
				continue;
			}
			store_ok(engine, status, "downloading", unit->name);
			return;
		}
		if (base[0] && !strcmp(held, base))
		{
			/* This device moved on and the cloud did not. (A save writer's file in the cloud's record goes with it: it
			   is on the device that made it, and nothing reads it back.) */
			status = unit_upload(engine, unit, cloud.tag);
			if (status == CLOUD_CHANGED)
			{
				record_refresh(engine, unit->name);
				continue;
			}
			store_ok(engine, status, "uploading", unit->name);
			return;
		}
		/* both changed, or they differ and were never in step: keep the further along, set the other aside */
		if (!verdict)
			verdict = strcmp(unit->hash, held) > 0 ? 1 : -1;
		if (verdict > 0)
		{
			status = unit_copy_cloud(engine, &cloud, "conflict");
			if (status == CLOUD_OK)
				status = unit_upload(engine, unit, cloud.tag);
			if (status == CLOUD_CHANGED)
			{
				record_refresh(engine, unit->name);
				continue;
			}
			if (store_ok(engine, status, "settling", unit->name))
			{
				engine_log(engine, "%s: two devices differed; this device's version was kept, the cloud's set aside", unit->name);
				conflict_notice(engine, unit, &cloud_summary, 1);
				state_save(engine);
			}
			return;
		}
		status = unit_copy_local(engine, unit, "conflict");
		if (!store_ok(engine, status, "setting aside", unit->name))
			return;
		if (!engine->launch)
		{
			/* the copy is safe in the cloud; the local files change at the next launch */
			engine->pending = 1;
			return;
		}
		status = unit_download(engine, slot, unit->saved_game, &cloud);
		if (status == CLOUD_CHANGED)
		{
			record_refresh(engine, unit->name);
			continue;
		}
		if (store_ok(engine, status, "settling", unit->name))
		{
			engine_log(engine, "%s: two devices differed; the cloud's version was kept, this device's set aside", unit->name);
			conflict_notice(engine, unit, &cloud_summary, 0);
			state_save(engine);
		}
		return;
	}
	engine->pending = 1;
}

/* ---------- one slot */

/* marks a record deleted (or live again), its payload kept */
static enum cloud_status record_mark(struct cloud_engine *engine, const struct cloud_record *record, const char *state)
{
	struct cloud_record marked = *record;
	enum cloud_status status;

	meta_set(marked.meta, "state", state);
	meta_set(marked.meta, "markedBy", engine->device_id);
	/* the device that knew what it deleted; a build that deletes without looking changes markedBy alone */
	meta_set(marked.meta, "knownTo", strcmp(state, "deleted") ? "" : engine->device_id);
	record_stamp(engine, &marked);
	status = engine->store.save(engine->store.context, &marked, NULL, 0, record->tag, marked.tag, sizeof(marked.tag));
	if (status == CLOUD_OK)
		record_put(engine, &marked);
	return status;
}

/* whether a record is one of the slot's current saved games */
static int saved_game_of(const struct cloud_record *record, const char *slot)
{
	return !record->copy && !strncmp(record->name, "save-", 5) && !strncmp(record->name + 5, slot, 12) && record->name[17] == '-';
}

/* The slot's saved-game records follow its profile into deletion, or back. CLOUD_CHANGED when another device
   saved one meanwhile, else the first failure. */
static enum cloud_status saved_games_mark(struct cloud_engine *engine, const char *slot, const char *state)
{
	enum cloud_status result = CLOUD_OK;
	int i;

	for (i = 0; i < engine->record_count; i++)
	{
		struct cloud_record record = engine->records[i];
		enum cloud_status status;

		if (!saved_game_of(&record, slot) || !record_usable(&record) || record_deleted(&record) == !strcmp(state, "deleted"))
			continue;
		status = record_mark(engine, &record, state);
		if (status == CLOUD_OK)
			base_drop(engine, record.name);
		else
		{
			engine->pending = 1;
			if (result == CLOUD_OK || status == CLOUD_CHANGED)
				result = status;
		}
	}
	return result;
}

/* whether this device had the saved game's version itself: the one it was in step with, or the one it sent */
static int saved_game_held(struct cloud_engine *engine, const struct cloud_record *record)
{
	int base = base_index(engine, record->name);

	return base >= 0 && (!strcmp(engine->bases[base].hash, record->hash) || !strcmp(engine->bases[base].sent, record->hash));
}

/* A profile's deletion takes along a saved game this device only saw listed (one its build cannot load): its bytes
   were never here, so the device that made it is the only one that has them, and removes them when it meets the
   deletion. They are set aside first, as any version is that a device loses without its player having deleted it
   there. CLOUD_CHANGED when another device saved over one meanwhile, else the first failure. */
static enum cloud_status saved_games_keep_unheld(struct cloud_engine *engine, const char *slot)
{
	int i;

	for (i = 0; i < engine->record_count; i++)
	{
		/* (the list moves when the copy is added to it) */
		const struct cloud_record record = engine->records[i];
		enum cloud_status status;

		if (!saved_game_of(&record, slot) || !record_usable(&record) || record_deleted(&record) || saved_game_held(engine, &record))
			continue;
		status = unit_copy_cloud(engine, &record, "deleted");
		if (status != CLOUD_OK)
			return status;
	}
	return CLOUD_OK;
}

/* The saved game a profile's deletion would take along though this device did not know it, or NULL: known is the
   version it had in step or sent, or, of one it cannot load, the version iCloud held at the end of the last pass. */
static const struct cloud_record *saved_game_unknown(struct cloud_engine *engine, const char *slot)
{
	const char *key = key_of(engine, slot);
	int i, j;

	for (i = 0; i < engine->record_count; i++)
	{
		const struct cloud_record *record = &engine->records[i];

		if (!saved_game_of(record, slot) || record_deleted(record) || saved_game_held(engine, record))
			continue;
		if ((key[0] && strcmp(record->name + 18, key)) ||
			(engine->config.state_size && meta_number(record->meta, "stateSize") != engine->config.state_size))
		{
			for (j = 0; j < engine->seen_count; j++)
				if (!strcmp(engine->seen[j].name, record->name) && !strcmp(engine->seen[j].hash, record->hash))
					break;
			if (j < engine->seen_count)
				continue;
		}
		return record;
	}
	return NULL;
}

/* at the end of a pass: the saved games iCloud holds now; a slot whose deletion still waits keeps what was seen before it */
static void saved_games_seen(struct cloud_engine *engine)
{
	static struct seen_record seen[MAX_BASES];
	int i, count = 0;

	memset(seen, 0, sizeof(seen));
	for (i = 0; i < engine->seen_count; i++)
	{
		char slot[CLOUD_SLOT_ID_SIZE];

		snprintf(slot, sizeof(slot), "%.12s", engine->seen[i].name + 5);
		if (delete_index(engine, slot) >= 0)
			seen[count++] = engine->seen[i];
	}
	for (i = 0; i < engine->record_count && count < MAX_BASES; i++)
	{
		const struct cloud_record *record = &engine->records[i];
		char slot[CLOUD_SLOT_ID_SIZE];

		snprintf(slot, sizeof(slot), "%.12s", strlen(record->name) > 5 ? record->name + 5 : "");
		if (!saved_game_of(record, slot) || record_deleted(record) || strlen(record->hash) != 64 || delete_index(engine, slot) >= 0)
			continue;
		copy_text(seen[count].name, CLOUD_RECORD_NAME_SIZE, record->name);
		copy_text(seen[count++].hash, CLOUD_HASH_SIZE, record->hash);
	}
	if (count == engine->seen_count && !memcmp(seen, engine->seen, sizeof(seen[0]) * (size_t)count))
		return;
	memcpy(engine->seen, seen, sizeof(seen));
	engine->seen_count = count;
	engine->dirty = 1;
}

/* The game deleted this slot here: the cloud's records are marked deleted when they are still the versions this
   device knew, profile and saved games alike. A saved game another device made since is progress the player
   did not see when deleting: then nothing is deleted there, and the profile comes back at the next launch. */
static void slot_apply_delete(struct cloud_engine *engine, const char *slot)
{
	char unit[CLOUD_RECORD_NAME_SIZE], by[64] = "";
	struct cloud_record *record;
	int index = delete_index(engine, slot), begun;
	enum cloud_status status;

	if (index < 0)
		return;
	snprintf(unit, sizeof(unit), "slot-%s", slot);
	record = record_find(engine, unit);
	if (record && record_usable(record) && !record_deleted(record))
	{
		status = engine->deletes[index].hash[0] ? record_look_into(engine, record, engine->deletes[index].hash) : CLOUD_OK;
		if (status == CLOUD_CHANGED)
			status = record_look_into(engine, record_find(engine, unit), engine->deletes[index].hash);
		if (status != CLOUD_OK)
		{
			/* what it holds is not known, so neither is whether another device changed it: tried again at the next pass */
			store_ok(engine, status, "looking into", unit);
			return;
		}
		record = record_find(engine, unit);
	}
	/* one this device marked in an earlier pass that did not get to the saved games */
	begun = record && record_usable(record) && record_deleted(record) &&
		cloud_meta_get(record->meta, "markedBy", by, sizeof(by)) && !strcmp(by, engine->device_id);
	if (record && record_usable(record) && (begun || !record_deleted(record)) &&
		(!strcmp(record->hash, engine->deletes[index].hash) || !strcmp(content_of(engine, record), engine->deletes[index].hash)))
	{
		const struct cloud_record *unknown = saved_game_unknown(engine, slot);
		int known = !unknown;

		if (unknown && !begun)
		{
			struct cloud_record fetched;
			uint8_t *payload = NULL;
			size_t size = 0;

			/* The profile comes back for that saved game, so not before it can be had: until then neither is touched
			   and the deletion waits. */
			status = engine->store.fetch(engine->store.context, unknown->name, &fetched, &payload, &size);
			free(payload);
			if (!store_ok(engine, status, "looking into", unknown->name))
				return;
		}
		status = CLOUD_OK;
		if (known)
		{
			status = saved_games_keep_unheld(engine, slot);
			if (status == CLOUD_CHANGED)
			{
				known = 0;
				status = CLOUD_OK;
			}
			else if (status != CLOUD_OK)
			{
				/* nothing is deleted before the copy exists: tried again at the next pass */
				store_ok(engine, status, "keeping a saved game of", unit);
				engine->pending = 1;
				return;
			}
			record = record_find(engine, unit);
		}
		if (known && !begun)
		{
			struct cloud_record current = *record;

			status = record_mark(engine, &current, "deleted");
			begun = status == CLOUD_OK;
		}
		if (known && begun)
		{
			status = saved_games_mark(engine, slot, "deleted");
			known = status != CLOUD_CHANGED;
		}
		if (!known)
		{
			engine_log(engine, "%s was deleted on this device, but another device has saved in it since; it comes back", slot);
			status = CLOUD_OK;
			if (begun)
			{
				struct cloud_record current = *record_find(engine, unit);

				status = record_mark(engine, &current, "live");
				if (status == CLOUD_OK)
					status = saved_games_mark(engine, slot, "live");
				if (status == CLOUD_CHANGED)
					status = CLOUD_OK;
			}
			engine->pending = 1;
		}
		else if (status == CLOUD_OK)
			engine_log(engine, "%s was deleted on this device; the cloud keeps it as a deleted copy", slot);
		if (status == CLOUD_RETRY || status == CLOUD_QUOTA)
		{
			/* tried again at the next pass */
			engine->pending = 1;
			return;
		}
	}
	/* another device changed it meanwhile, or the cloud never had it: nothing to delete there */
	base_drop(engine, unit);
	delete_drop(engine, slot);
}

/* which of the cloud's saved games a slot without one takes: the one this device last had, else one
   written by this same game build, else the newest of this build's size */
static const struct cloud_record *saved_game_to_adopt(struct cloud_engine *engine, const char *slot)
{
	char prefix[24], image[CLOUD_TEXT_SIZE * 2];
	const struct cloud_record *best = NULL;
	long long best_rank = -1;
	const char *known = key_of(engine, slot);
	int i;

	snprintf(prefix, sizeof(prefix), "save-%s-", slot);
	for (i = 0; i < engine->record_count; i++)
	{
		const struct cloud_record *record = &engine->records[i];
		long long rank;

		if (record->copy || strncmp(record->name, prefix, strlen(prefix)) || !record_usable(record) || record_deleted(record))
			continue;
		if (engine->config.state_size && meta_number(record->meta, "stateSize") != engine->config.state_size)
			continue;
		rank = meta_number(record->meta, "modified") & 0xffffffffffLL;
		if (known[0] && !strcmp(record->name + strlen(prefix), known))
			rank += 2LL << 40;
		else if (cloud_meta_get(record->meta, "image", image, sizeof(image)) && engine->image[0] && !strcmp(image, engine->image))
			rank += 1LL << 40;
		if (rank > best_rank)
		{
			best_rank = rank;
			best = record;
		}
	}
	return best;
}

/* Whether a saved game's record is this version, deleted by a device that knew it. Format 1 builds marked whatever was
   there, so of their deletions only one of the device's own saved game counts. */
static int deleted_knowingly(const struct cloud_record *record, const char *hash)
{
	char knew[64] = "", by[64] = "", made[64] = "";

	if (!record || !record_deleted(record) || strcmp(record->hash, hash))
		return 0;
	cloud_meta_get(record->meta, "knownTo", knew, sizeof(knew));
	cloud_meta_get(record->meta, "markedBy", by, sizeof(by));
	cloud_meta_get(record->meta, "deviceID", made, sizeof(made));
	return by[0] && (!strcmp(by, knew) || !strcmp(by, made));
}

static void slot_sync(struct cloud_engine *engine, const char *id)
{
	struct local_slot local;
	struct unit profile, saved_game;
	char unit_name[CLOUD_RECORD_NAME_SIZE];

	local_read(engine, id, engine->settle, &local);
	if (local.status == LOCAL_BUSY || local.status == LOCAL_FOREIGN)
	{
		if (local.status == LOCAL_BUSY)
			engine->pending = engine->slots_unread = 1;
		else
			engine_log(engine, "%s holds files these rules do not cover; it is left alone", id);
		local_free(&local);
		return;
	}
	if (local.status == LOCAL_ABSENT || delete_index(engine, id) >= 0)
		slot_apply_delete(engine, id);
	if (delete_index(engine, id) >= 0)
	{
		local_free(&local);
		return;
	}

	memset(&profile, 0, sizeof(profile));
	snprintf(profile.name, sizeof(profile.name), "slot-%s", id);
	if (engine->older_bases && local.status == LOCAL_OK && local.writers_files)
	{
		char older[CLOUD_HASH_SIZE];
		int base = base_index(engine, profile.name);

		/* not changed here since an earlier build was in step: in step as this build counts the files */
		if (base >= 0 && strcmp(engine->bases[base].hash, local.profile_hash))
		{
			/* (a file that cannot be read now may be read at a later pass, if the base is still the earlier build's then) */
			if (!local_older_hash(engine, &local, older))
				engine->slots_unread = 1;
			else if (!strcmp(engine->bases[base].hash, older))
			{
				copy_text(engine->bases[base].hash, CLOUD_HASH_SIZE, local.profile_hash);
				engine->dirty = 1;
			}
		}
	}
	profile.slot = &local;
	profile.local = local.status == LOCAL_OK;
	profile.hash = local.profile_hash;
	profile.summary = &local.profile_summary;
	/* a deletion elsewhere takes the directory only when its saved game was deleted with it, and knowingly */
	snprintf(unit_name, sizeof(unit_name), "save-%s-%s", id, local.saved_game_key);
	unit_sync(engine, &profile, local.saved_game == 0 ||
		(local.saved_game == 1 && deleted_knowingly(record_find(engine, unit_name), local.saved_game_hash)));
	local_free(&local);

	/* the saved game, in a slot that is (still, or now) on this device; while the profile's record is a deleted one,
	   its saved games wait for what becomes of it */
	if (record_find(engine, profile.name) && record_deleted(record_find(engine, profile.name)))
		return;
	local_read(engine, id, engine->settle, &local);
	if (local.status == LOCAL_OK && local.saved_game >= 0)
	{
		memset(&saved_game, 0, sizeof(saved_game));
		saved_game.slot = &local;
		saved_game.saved_game = 1;
		saved_game.summary = &local.saved_game_summary;
		if (local.saved_game == 1)
		{
			snprintf(saved_game.name, sizeof(saved_game.name), "save-%s-%s", id, local.saved_game_key);
			saved_game.local = 1;
			saved_game.hash = local.saved_game_hash;
			key_set(engine, id, local.saved_game_key);
			unit_sync(engine, &saved_game, deleted_knowingly(record_find(engine, saved_game.name), saved_game.hash));
		}
		else
		{
			const struct cloud_record *adopt = saved_game_to_adopt(engine, id);

			if (adopt)
			{
				copy_text(saved_game.name, sizeof(saved_game.name), adopt->name);
				saved_game.hash = "";
				unit_sync(engine, &saved_game, 0);
			}
		}
	}
	local_free(&local);
}

/* Whether the player still has to say which of two versions to keep, this copy being one. Only the device that set it
   aside knows: it has the notice until it is answered. Another device leaves the copy alone. */
static int copy_awaited(const struct cloud_engine *engine, const struct cloud_record *copy)
{
	char by[33];
	int i;

	if (!cloud_meta_get(copy->meta, "asideBy", by, sizeof(by)) || !by[0])
		return 0;
	if (strcmp(by, engine->device_id))
		return 1;
	for (i = 0; i < engine->notice_count; i++)
		if (engine->notices[i].kind == CLOUD_NOTICE_CONFLICT && !strcmp(engine->notices[i].unit, copy->unit))
			return 1;
	return 0;
}

/* Removes the oldest set-aside copies of each unit beyond CLOUD_MAX_COPIES. The copy of a conflict that is not answered
   may be all that is left of what was played on a device that is away: the limit gives, not the copy.
   The copies set aside without a word come with ordinary play, one each time an earlier level is played again on another
   device, so they make room among themselves alone. Two are kept: the newest is the one a restore gives, and the one
   before it is the last with progress that the newest may lack, when that device replayed twice. */
static void copies_prune(struct cloud_engine *engine)
{
	int i, j;

	for (i = 0; i < engine->record_count; i++)
	{
		const struct cloud_record *record = &engine->records[i];
		long long copied = meta_number(record->meta, "copied");
		int update = copy_is_update(record), most = update ? CLOUD_MAX_UPDATE_COPIES : CLOUD_MAX_COPIES, newer = 0;

		if (!record->copy || !record_usable(record))
			continue;
		for (j = 0; j < engine->record_count; j++)
		{
			const struct cloud_record *other = &engine->records[j];
			long long other_copied = meta_number(other->meta, "copied");

			if (j != i && other->copy && !strcmp(other->unit, record->unit) && copy_is_update(other) == update &&
				(other_copied > copied || (other_copied == copied && strcmp(other->name, record->name) > 0)))
				newer++;
		}
		if (newer >= most && !copy_awaited(engine, record))
		{
			char name[CLOUD_RECORD_NAME_SIZE], tag[CLOUD_TAG_SIZE];

			/* another device may have set it aside once more since the list was read, and count on it */
			copy_text(name, sizeof(name), record->name);
			copy_text(tag, sizeof(tag), record->tag);
			record_refresh(engine, name);
			record = record_find(engine, name);
			if (!record || strcmp(record->tag, tag))
			{
				i = -1;
				continue;
			}
			if (engine->store.remove(engine->store.context, name) == CLOUD_OK)
			{
				engine_log(engine, "removed the oldest set-aside copy %s", name);
				record_forget(engine, name);
				i = -1;
			}
		}
	}
}

/* ---------- a pass */

static enum cloud_state pass_end(struct cloud_engine *engine, enum cloud_state state)
{
	engine->state = state;
	free(engine->records);
	engine->records = NULL;
	engine->record_count = 0;
	state_save(engine);
	return state;
}

/* The bases of a device that never saw a marker (it synced with a format 1 build until now). One is of this zone when
   its record is still the very save it was made of, by the store's version and the contents. Of the others nothing
   tells whether the record moved on in this zone or was made in a new one. */
static void bases_doubt(struct cloud_engine *engine)
{
	int i;

	for (i = 0; i < engine->base_count; i++)
	{
		const struct cloud_record *record = record_find(engine, engine->bases[i].unit);

		engine->bases[i].unproven = record && engine->bases[i].hash[0] &&
			(strcmp(record->tag, engine->bases[i].tag) || (strcmp(record->hash, engine->bases[i].hash) &&
			strcmp(content_of(engine, record), engine->bases[i].hash)));
	}
	/* a cut download's note has no version to tell by; its files are compared with the record instead */
	engine->receiving_count = 0;
	engine->dirty = 1;
}

/* The zone's marker: made when there is none, and this device's bases forgotten when it is not the one they were
   made under. Bases that were made without one are kept, and doubted where they cannot be shown to be of this zone. */
static enum cloud_status zone_check(struct cloud_engine *engine)
{
	struct cloud_record *marker, made;
	enum cloud_status status;
	int attempt;

	for (attempt = 0; attempt < 3; attempt++)
	{
		uint8_t bytes[16] = { 0 };

		marker = record_find(engine, CLOUD_MARKER);
		if (marker)
		{
			if (marker->min_format > CLOUD_FORMAT || strlen(marker->hash) != 32)
			{
				engine->newer = 1;
				return CLOUD_OK;
			}
			engine->zone_format = marker->min_format;
			if (strcmp(engine->epoch, marker->hash))
			{
				if (!engine->epoch[0])
					bases_doubt(engine);
				else
				{
					/* also with no base at all: a note of a cut download or a deletion is of the old zone just the same */
					engine_log(engine, "iCloud's saves are not known to be the ones this device was in step with; everything is compared afresh");
					bases_forget(engine);
				}
				copy_text(engine->epoch, sizeof(engine->epoch), marker->hash);
				engine->dirty = 1;
			}
			return CLOUD_OK;
		}
		/* A zone that is empty, or that lost the marker this device knew, begins here: format 1 builds stay out.
		   One they filled and still use stays open to them. */
		memset(&made, 0, sizeof(made));
		copy_text(made.name, sizeof(made.name), CLOUD_MARKER);
		copy_text(made.unit, sizeof(made.unit), CLOUD_MARKER);
		made.format = CLOUD_FORMAT;
		made.min_format = engine->epoch[0] || !engine->record_count ? CLOUD_MARKED_FORMAT : CLOUD_MIN_FORMAT;
		if (engine->config.random)
			engine->config.random(engine->config.context, bytes, sizeof(bytes));
		hex_of(bytes, 16, made.hash);
		status = engine->store.save(engine->store.context, &made, NULL, 0, "", made.tag, sizeof(made.tag));
		if (status == CLOUD_OK)
			record_put(engine, &made);
		else if (status == CLOUD_QUOTA)
		{
			/* No room for it: the next pass tries again. A zone that lost the marker this device knew is not the one
			   its bases are of, so this pass goes on without them; one that never had a marker is taken for the one it
			   was in step with, as builds before the marker did, and its bases are doubted once there is one. */
			char epoch[sizeof(engine->epoch)];

			copy_text(epoch, sizeof(epoch), engine->epoch);
			engine->quota = 1;
			engine->zone_format = made.min_format;
			if (epoch[0])
				bases_forget(engine);
			copy_text(engine->epoch, sizeof(engine->epoch), epoch);
			return CLOUD_OK;
		}
		else if (status == CLOUD_CHANGED)
		{
			/* another device made it meanwhile */
			free(engine->records);
			engine->records = NULL;
			engine->record_count = 0;
			status = engine->store.list(engine->store.context, &engine->records, &engine->record_count);
			if (status != CLOUD_OK)
				return status;
		}
		else
			return status;
	}
	return CLOUD_RETRY;
}

/* the signed-in account's hash; a store that names none has failed */
static enum cloud_status account_now(struct cloud_engine *engine, char hash[CLOUD_HASH_SIZE])
{
	char identifier[256] = "";
	enum cloud_status status = engine->store.account(engine->store.context, identifier, sizeof(identifier));

	if (status == CLOUD_OK && !identifier[0])
		return CLOUD_FAILED;
	if (status == CLOUD_OK)
		cloud_sha256_hex((const uint8_t *)identifier, strlen(identifier), hash);
	return status;
}

/* the account, then the cloud's records; 0 with the pass's state set when the pass cannot go on */
static int pass_begin(struct cloud_engine *engine, enum cloud_state *state)
{
	char hash[CLOUD_HASH_SIZE];
	enum cloud_status status;

	engine->pending = engine->quota = engine->newer = engine->failed = engine->uploaded = engine->slots_unread = 0;
	deletes_take(engine);
	if (engine->paused == CLOUD_STATE_CLOUD_DELETED)
	{
		*state = CLOUD_STATE_CLOUD_DELETED;
		return 0;
	}
	status = account_now(engine, hash);
	if (engine->paused && status != CLOUD_OK)
	{
		*state = (enum cloud_state)engine->paused;
		return 0;
	}
	if (status != CLOUD_OK)
	{
		*state = status == CLOUD_NO_ACCOUNT ? CLOUD_STATE_NO_ACCOUNT : status == CLOUD_RETRY ? CLOUD_STATE_PENDING :
			CLOUD_STATE_FAILED;
		return 0;
	}
	if (!engine->account[0])
	{
		copy_text(engine->account, sizeof(engine->account), hash);
		engine->dirty = 1;
	}
	else if (strcmp(engine->account, hash))
	{
		/* another person's cloud: nothing moves either way until the player says so */
		if (!engine->paused || strcmp(engine->pending_account, hash))
		{
			engine->paused = CLOUD_STATE_ACCOUNT_CHANGED;
			copy_text(engine->pending_account, sizeof(engine->pending_account), hash);
			engine->dirty = 1;
			question_ask(engine);
			engine_log(engine, "the iCloud account is not the one these saves were synced with; waiting for the player");
		}
		*state = CLOUD_STATE_ACCOUNT_CHANGED;
		return 0;
	}
	else if (engine->paused)
	{
		/* the account these saves belong to is signed in again: nothing is left to ask */
		engine->paused = 0;
		engine->pending_account[0] = 0;
		engine->dirty = 1;
		question_drop(engine);
		engine_log(engine, "the iCloud account these saves were synced with is back");
	}
	status = engine->store.list(engine->store.context, &engine->records, &engine->record_count);
	/* a zone that is gone although this device synced with it was deleted, by the player in the
	   system's settings or from another device: the same question either way */
	if (status == CLOUD_ZONE_DELETED || (status == CLOUD_NO_ZONE && engine->base_count))
	{
		/* the player deleted the cloud's copy: nothing is uploaded again without asking */
		bases_forget(engine);
		if (!cloud_local_slot_count(engine->save_root))
		{
			*state = CLOUD_STATE_IDLE;
			return 0;
		}
		engine->paused = CLOUD_STATE_CLOUD_DELETED;
		engine->dirty = 1;
		question_ask(engine);
		engine_log(engine, "the saves were deleted from iCloud; waiting for the player");
		*state = CLOUD_STATE_CLOUD_DELETED;
		return 0;
	}
	if (status == CLOUD_NO_ZONE)
	{
		/* first use */
		status = engine->store.create_zone(engine->store.context);
		engine->records = NULL;
		engine->record_count = 0;
	}
	if (status == CLOUD_OK)
		status = zone_check(engine);
	if (status != CLOUD_OK)
	{
		*state = status == CLOUD_NO_ACCOUNT ? CLOUD_STATE_NO_ACCOUNT : status == CLOUD_FAILED ? CLOUD_STATE_FAILED :
			status == CLOUD_QUOTA ? CLOUD_STATE_QUOTA : CLOUD_STATE_PENDING;
		return 0;
	}
	if (engine->newer)
	{
		/* the whole zone is a newer build's */
		*state = pass_state(engine);
		return 0;
	}
	return 1;
}

static enum cloud_state pass_state(struct cloud_engine *engine)
{
	if (engine->quota)
	{
		if (!engine->quota_noticed)
		{
			engine->quota_noticed = 1;
			notice_simple(engine, CLOUD_NOTICE_QUOTA);
		}
	}
	else if (engine->uploaded && engine->quota_noticed)
	{
		engine->quota_noticed = 0;
		engine->dirty = 1;
	}
	if (engine->newer && !engine->newer_noticed)
	{
		engine->newer_noticed = 1;
		notice_simple(engine, CLOUD_NOTICE_NEWER_FORMAT);
	}
	else if (!engine->newer && engine->newer_noticed)
	{
		engine->newer_noticed = 0;
		engine->dirty = 1;
	}
	return engine->failed ? CLOUD_STATE_FAILED : engine->quota ? CLOUD_STATE_QUOTA : engine->newer ? CLOUD_STATE_NEWER_FORMAT :
		engine->pending ? CLOUD_STATE_PENDING : CLOUD_STATE_IDLE;
}

enum cloud_state cloud_engine_sync(struct cloud_engine *engine, enum cloud_pass launch)
{
	char ids[CLOUD_MAX_SLOTS * 2][CLOUD_SLOT_ID_SIZE];
	char slot[CLOUD_SLOT_ID_SIZE], key[CLOUD_KEY_SIZE];
	enum cloud_state state = CLOUD_STATE_IDLE;
	int count, i, j;

	engine->launch = launch == CLOUD_PASS_LAUNCH;
	/* the game writes its files while it runs, and at no other time */
	engine->settle = launch == CLOUD_PASS_RUNNING;
	if (!pass_begin(engine, &state))
		return pass_end(engine, state);
	/* every slot this device has, the cloud has, or this device remembers */
	count = local_slot_ids(engine->save_root, ids, CLOUD_MAX_SLOTS);
	for (i = 0; i < engine->record_count + engine->base_count + engine->delete_count; i++)
	{
		const char *unit = i < engine->record_count ? engine->records[i].unit :
			i < engine->record_count + engine->base_count ? engine->bases[i - engine->record_count].unit : NULL;

		if (unit)
		{
			if (!unit_parse(unit, slot, key))
			{
				/* a record of a kind this build does not know */
				if (i < engine->record_count && engine->records[i].min_format > CLOUD_FORMAT)
					engine->newer = 1;
				continue;
			}
		}
		else
			copy_text(slot, sizeof(slot), engine->deletes[i - engine->record_count - engine->base_count].slot);
		for (j = 0; j < count; j++)
			if (!strcmp(ids[j], slot))
				break;
		if (j == count && count < CLOUD_MAX_SLOTS * 2)
			copy_text(ids[count++], CLOUD_SLOT_ID_SIZE, slot);
	}
	for (i = 0; i < count; i++)
		slot_sync(engine, ids[i]);
	copies_prune(engine);
	saved_games_seen(engine);
	if (engine->older_bases && !engine->slots_unread)
	{
		engine->older_bases = 0;
		engine->dirty = 1;
	}
	return pass_end(engine, pass_state(engine));
}

enum cloud_state cloud_engine_state(const struct cloud_engine *engine)
{
	return engine->state;
}

int cloud_engine_synced_slots(const struct cloud_engine *engine)
{
	int i, count = 0;

	for (i = 0; i < engine->base_count; i++)
		count += !strncmp(engine->bases[i].unit, "slot-", 5);
	return count;
}

/* The game notes a deletion on its own thread while a pass takes the notes on another. Held from the note's
   open to its close, and for the rename that takes the file: otherwise a note could be written to a file that
   was already read and is about to be removed, and the deleted save would be restored. */
static pthread_mutex_t deletes_file_lock = PTHREAD_MUTEX_INITIALIZER;

void cloud_note_local_delete(const char *state_path, const char *slot)
{
	static unsigned serial;
	char path[1100], line[CLOUD_SLOT_ID_SIZE + DELETES_NOTE_SIZE + 3];
	struct timespec now;
	int fd;

	if (!cloud_slot_id_valid(slot))
		return;
	snprintf(path, sizeof(path), "%s.deleted", state_path);
	clock_gettime(CLOCK_REALTIME, &now);
	pthread_mutex_lock(&deletes_file_lock);
	/* the second line names the note (an earlier build passes over it): two notes never have the same name, also when
	   they are about the same profile */
	snprintf(line, sizeof(line), "%s\n#%llx-%lx-%x-%x\n", slot, (unsigned long long)now.tv_sec, (unsigned long)now.tv_nsec,
		(unsigned)getpid(), ++serial);
	fd = open(path, O_WRONLY | O_CREAT | O_APPEND, 0644);
	if (fd >= 0)
	{
		if (write(fd, line, strlen(line)) == (ssize_t)strlen(line))
			fsync(fd);
		close(fd);
	}
	pthread_mutex_unlock(&deletes_file_lock);
}

/* reads one note file into the engine; the state file that lets it go is still owed. 0 when there is none */
static int deletes_read(struct cloud_engine *engine, const char *taken)
{
	char path[1100], line[CLOUD_SLOT_ID_SIZE + DELETES_NOTE_SIZE + 3], note[DELETES_NOTE_SIZE] = "";
	FILE *file;
	int none;

	snprintf(path, sizeof(path), "%s.deleted", engine->state_path);
	/* one left by an app that ended before the state file was written is read again, against the same state file. One
	   whose name is in the state file was read, and only has to go. */
	pthread_mutex_lock(&deletes_file_lock);
	none = access(taken, F_OK) != 0 && rename(path, taken) != 0;
	pthread_mutex_unlock(&deletes_file_lock);
	if (none)
		return 0;
	file = fopen(taken, "r");
	while (file && fgets(line, sizeof(line), file))
	{
		line[strcspn(line, "\r\n")] = 0;
		if (line[0] == '#')
			copy_text(note, sizeof(note), line + 1);
	}
	if (file)
		rewind(file);
	while (file && !(note[0] && !strcmp(note, engine->deletes_note)) && fgets(line, sizeof(line), file))
	{
		line[strcspn(line, "\r\n")] = 0;
		cloud_engine_local_delete(engine, line);
	}
	if (!file)
		return 0;
	fclose(file);
	copy_text(engine->deletes_note, sizeof(engine->deletes_note), note);
	engine->deletes_taken = 1;
	return 1;
}

static void deletes_take(struct cloud_engine *engine)
{
	char taken[1100];

	snprintf(taken, sizeof(taken), "%s.deleted.taken", engine->state_path);
	/* Until no note is left: behind one that an ended app had taken there can be a newer one, and a pass that began
	   without it would download the save it is about. One already read by this engine (deletes_taken) only owes the state
	   file. A note that could not be let go stays for the next pass. */
	while (engine->deletes_taken || deletes_read(engine, taken))
	{
		engine->dirty = 1;
		state_save(engine);
		if (engine->deletes_taken || access(taken, F_OK) == 0)
			return;
	}
}

void cloud_engine_local_delete(struct cloud_engine *engine, const char *slot)
{
	char unit[CLOUD_RECORD_NAME_SIZE];

	if (strlen(slot) != 12 || !cloud_slot_id_valid(slot) || delete_index(engine, slot) >= 0 ||
		engine->delete_count == CLOUD_MAX_SLOTS)
		return;
	snprintf(unit, sizeof(unit), "slot-%s", slot);
	copy_text(engine->deletes[engine->delete_count].slot, CLOUD_SLOT_ID_SIZE, slot);
	copy_text(engine->deletes[engine->delete_count++].hash, CLOUD_HASH_SIZE, base_hash(engine, unit));
	engine->dirty = 1;
	state_save(engine);
	engine_log(engine, "the game deleted %s", slot);
}

void cloud_engine_answer(struct cloud_engine *engine, int carry_on)
{
	if (!engine->paused)
		return;
	question_drop(engine);
	if (carry_on)
	{
		bases_forget(engine);
		if (engine->paused == CLOUD_STATE_ACCOUNT_CHANGED)
			copy_text(engine->account, sizeof(engine->account), engine->pending_account);
		else if (engine->store.create_zone(engine->store.context) != CLOUD_OK)
			engine_log(engine, "the zone could not be made now; it is made at the next pass");
		engine->paused = 0;
		engine->pending_account[0] = 0;
		engine_log(engine, "the player chose to sync this device's saves");
	}
	else
		engine_log(engine, "the player chose to keep this device's saves out of iCloud");
	engine->dirty = 1;
	state_save(engine);
}

enum cloud_status cloud_engine_restore_copy(struct cloud_engine *engine, const char *unit_name)
{
	char slot[CLOUD_SLOT_ID_SIZE], key[CLOUD_KEY_SIZE], current_name[CLOUD_RECORD_NAME_SIZE];
	struct cloud_record chosen, *current;
	struct local_slot local;
	struct unit unit;
	enum cloud_state state;
	enum cloud_status status = CLOUD_NOT_FOUND, sent = CLOUD_OK;
	long long best = -1;
	int i, found = 0, saved_game;

	engine->launch = 1;
	engine->settle = 0;
	if (!pass_begin(engine, &state))
	{
		pass_end(engine, state);
		return state == CLOUD_STATE_NO_ACCOUNT ? CLOUD_NO_ACCOUNT : CLOUD_RETRY;
	}
	for (i = 0; i < engine->record_count; i++)
	{
		const struct cloud_record *record = &engine->records[i];
		long long when = meta_number(record->meta, record->copy ? "copied" : "modified");

		if (!record_usable(record) || (!record->copy && !(record_deleted(record) && !strncmp(record->name, "slot-", 5))) ||
			(unit_name && strcmp(record->unit, unit_name)))
			continue;
		/* a copy of what the unit holds now is not the other one: it was restored before, and stays, because another
		   device may count on it at this moment */
		current = record_find(engine, record->unit);
		if (record->copy && current && !record_deleted(current) && !strcmp(current->hash, record->hash))
			continue;
		/* a saved game set aside when its profile was deleted goes back with the profile, whose deleted record is the
		   one to restore: alone it has no profile to go into */
		if (record->copy && !strncmp(record->unit, "save-", 5) && strlen(record->unit) > 17)
		{
			char profile[CLOUD_RECORD_NAME_SIZE];
			const struct cloud_record *owner;

			snprintf(profile, sizeof(profile), "slot-%.12s", record->unit + 5);
			owner = record_find(engine, profile);
			if (owner && record_deleted(owner))
				continue;
		}
		if (when > best || !found)
		{
			best = when;
			chosen = *record;
			found = 1;
		}
	}
	if (!found)
	{
		pass_end(engine, CLOUD_STATE_IDLE);
		return CLOUD_NOT_FOUND;
	}
	unit_parse(chosen.unit, slot, key);
	saved_game = key[0] != 0;
	local_read(engine, slot, 0, &local);
	if (local.status == LOCAL_BUSY || local.status == LOCAL_FOREIGN || (saved_game && local.status != LOCAL_OK) ||
		(saved_game && local.saved_game < 0))
	{
		local_free(&local);
		pass_end(engine, CLOUD_STATE_PENDING);
		return CLOUD_FAILED;
	}
	/* what is on this device now must be in the cloud before it is replaced */
	memset(&unit, 0, sizeof(unit));
	unit.slot = &local;
	unit.saved_game = saved_game;
	unit.local = saved_game ? local.saved_game == 1 : local.status == LOCAL_OK;
	unit.hash = saved_game ? local.saved_game_hash : local.profile_hash;
	unit.summary = saved_game ? &local.saved_game_summary : &local.profile_summary;
	if (saved_game)
		snprintf(unit.name, sizeof(unit.name), "save-%s-%s", slot, local.saved_game == 1 ? local.saved_game_key : key);
	else
		snprintf(unit.name, sizeof(unit.name), "slot-%s", slot);
	status = CLOUD_OK;
	if (unit.local && strcmp(unit.hash, chosen.hash))
	{
		struct cloud_record *mine = record_find(engine, unit.name);

		if (!mine || record_deleted(mine) || strcmp(mine->hash, unit.hash))
			status = unit_copy_local(engine, &unit, "swap");
	}
	/* and the cloud's current version of the unit being restored is set aside */
	copy_text(current_name, sizeof(current_name), chosen.unit);
	current = record_find(engine, current_name);
	if (status == CLOUD_OK && chosen.copy && current && record_usable(current) && !record_deleted(current) &&
		strcmp(current->hash, chosen.hash))
		status = unit_copy_cloud(engine, current, "swap");
	if (status == CLOUD_OK)
		status = unit_download(engine, slot, saved_game, &chosen);
	local_free(&local);
	if (status == CLOUD_OK)
	{
		/* the restored bytes become the unit's current record */
		local_read(engine, slot, 0, &local);
		memset(&unit, 0, sizeof(unit));
		copy_text(unit.name, sizeof(unit.name), chosen.unit);
		unit.slot = &local;
		unit.saved_game = saved_game;
		unit.local = 1;
		unit.hash = saved_game ? local.saved_game_hash : local.profile_hash;
		unit.summary = saved_game ? &local.saved_game_summary : &local.profile_summary;
		current = record_find(engine, current_name);
		if (local.status != LOCAL_OK || strcmp(unit.hash, content_of(engine, &chosen)))
			status = CLOUD_FAILED;
		else if (chosen.copy)
		{
			char tag[CLOUD_TAG_SIZE] = "";

			/* until the bytes are up they are this device's own change on what the cloud holds, and the next pass sends
			   them if this one cannot: the restore is done either way, and a caller told otherwise would ask again and
			   swap the save back */
			base_drop(engine, unit.name);
			if (current)
			{
				copy_text(tag, sizeof(tag), current->tag);
				base_set(engine, unit.name, content_of(engine, current), tag);
			}
			sent = unit_upload(engine, &unit, tag);
		}
		else
		{
			/* a deleted profile comes back, with its saved games: those first, so that it is not back without them */
			status = saved_games_mark(engine, slot, "live");
			if (status == CLOUD_OK || status == CLOUD_CHANGED)
				status = record_mark(engine, &chosen, "live");
			if (status == CLOUD_OK)
				base_set(engine, chosen.unit, content_of(engine, &chosen), record_find(engine, chosen.unit)->tag);
		}
		if (saved_game && status == CLOUD_OK)
			key_set(engine, slot, key);
		local_free(&local);
	}
	if (status == CLOUD_OK)
		engine_log(engine, "restored %s", chosen.name);
	else
		engine_log(engine, "could not restore %s now", chosen.name);
	pass_end(engine, status == CLOUD_OK && sent == CLOUD_OK ? CLOUD_STATE_IDLE : CLOUD_STATE_PENDING);
	return status;
}

enum cloud_status cloud_engine_delete_cloud(struct cloud_engine *engine)
{
	enum cloud_status status = engine->store.delete_zone(engine->store.context);

	if (status == CLOUD_OK || status == CLOUD_NO_ZONE || status == CLOUD_ZONE_DELETED)
	{
		bases_forget(engine);
		engine->key_count = 0;
		engine->dirty = 1;
		state_save(engine);
		engine_log(engine, "deleted the saves from iCloud; the saves on this device stay");
		return CLOUD_OK;
	}
	return status;
}

static char *copy_string(const char *text)
{
	return strdup(text ? text : "");
}

struct cloud_engine *cloud_engine_create(const struct cloud_config *config, const struct cloud_store *store)
{
	struct cloud_engine *engine = calloc(1, sizeof(*engine));

	if (!engine)
		return NULL;
	engine->config = *config;
	engine->store = *store;
	engine->save_root = copy_string(config->save_root);
	engine->state_path = copy_string(config->state_path);
	engine->device = copy_string(config->device);
	engine->platform = copy_string(config->platform);
	engine->app = copy_string(config->app);
	engine->image = copy_string(config->image);
	state_load(engine);
	if (engine->paused)
		question_ask(engine);
	engine->state = engine->paused ? (enum cloud_state)engine->paused : CLOUD_STATE_PENDING;
	state_save(engine);
	return engine;
}

void cloud_engine_destroy(struct cloud_engine *engine)
{
	if (!engine)
		return;
	free(engine->records);
	free(engine->save_root); free(engine->state_path); free(engine->device); free(engine->platform);
	free(engine->app); free(engine->image);
	free(engine);
}
