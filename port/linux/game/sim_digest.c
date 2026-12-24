/*
SIM_DIGEST.C

debug.sim_digest. At the end of every game tick, one line in sim-digest.txt:
the tick and a 64-bit hash for each part ("system") of the simulation, so two
runs or two builds can be compared tick by tick. tools/sim_determinism_check.py
makes the runs and names the first tick and system that differ.

The systems are the two random seeds and every data array, memory pool and
cache of the game state (game_state.c's list, the one a checkpoint is checked
against, so a new array is hashed without a change here). What the game state
holds outside those (a system's few globals) is not hashed; what it leads to
in the arrays is.

- A free element is skipped: it keeps the bytes of what was there before.
- The seeds are hashed as the tick left them: a replay sets its own before
  the next tick, which would hide that the tick drew a different number.
- What a run may differ in is a row of the exclusion tables, with its reason.

It reads the game's memory and writes none of it. Off, it costs a test of one
variable a tick; the setting is read once, at the first tick.
*/

#include "cseries.h"
#include "data.h"
#include "memory_pool.h"
#include "lruv_cache.h"
#include "game_state.h"
#include "game.h"
#include "objects.h"
#include "object_types.h"
#include "units.h"
#include "sim_digest.h"
#include <stdio.h>
#include <stddef.h>

typedef unsigned long long sim_digest_hash;

#define SIM_DIGEST_SEED 0xcbf29ce484222325ull
#define SIM_DIGEST_PRIME 0x100000001b3ull

int config_boolean(const char *name);
void platform_log(const char *format, ...);
const char *guest_build_description(void);
void input_replay_random_seeds(unsigned long seeds[2], unsigned char set);
unsigned char input_replay_playing(void);

/* ---------- what is left out */

static const struct sim_digest_exclusion sim_digest_exclusions[] =
{
	{ "object", 0, SIM_DIGEST_FIELD(struct object_header_datum, datum), _sim_digest_address,
		"where the object lies in the memory pool; the object itself is hashed there" },
	{ "objects", ~0ul, SIM_DIGEST_FIELD(struct unit_datum, object.magic_number), _sim_digest_scratch,
		"the mark of the last query that visited the object, compared only with that query's own number" },
	{ "objects", FLAG(_object_type_biped) | FLAG(_object_type_vehicle),
		SIM_DIGEST_FIELD(struct unit_datum, unit.mouth_aperture), _sim_digest_timing,
		"follows the sound device's clock without debug.benchmark_lip_sync, and moves only the drawn face" },
	{ NULL }
};

static const struct sim_digest_exclusion *const sim_digest_exclusion_lists[] =
{
	sim_digest_exclusions,
	hs_thread_sim_digest_exclusions,
};

/* ---------- the hash

Each step can be undone, so two inputs that differ in one word never end the same. */

static sim_digest_hash sim_digest_bytes(
	sim_digest_hash hash,
	const void *memory,
	long size)
{
	const byte *bytes = memory;

	while (size > 0)
	{
		unsigned long word = 0;
		long step = size < 4 ? size : 4;

		csmemcpy(&word, bytes, step);
		hash = (hash ^ word) * SIM_DIGEST_PRIME;
		hash ^= hash >> 32;
		bytes += step;
		size -= step;
	}

	return hash;
}

/* an element or an object, without the fields the tables leave out */
static sim_digest_hash sim_digest_element(
	sim_digest_hash hash,
	const char *allocation,
	unsigned long object_type,
	const void *element,
	long size)
{
	long position = 0;

	while (position < size)
	{
		long first = size, last = size;
		short list;

		/* (the next field left out from here on; one that starts earlier and reaches past here too) */
		for (list = 0; list < NUMBEROF(sim_digest_exclusion_lists); list++)
		{
			const struct sim_digest_exclusion *row;

			for (row = sim_digest_exclusion_lists[list]; row->allocation; row++)
			{
				long start = MAX(row->offset, position);
				long end = MIN(row->offset + row->size, size);

				if (start < end && start < first && (!row->object_types || (row->object_types & object_type)) &&
					!strcmp(row->allocation, allocation))
				{
					first = start;
					last = end;
				}
			}
		}
		hash = sim_digest_bytes(hash, (const byte *)element + position, first - position);
		position = last;
	}

	return hash;
}

static sim_digest_hash sim_digest_data_array(
	sim_digest_hash hash,
	const char *allocation,
	const struct data_array *data)
{
	long index;

	hash = sim_digest_bytes(hash, &data->valid, sizeof(data->valid));
	if (!data->valid)
		return hash;
	hash = sim_digest_bytes(hash, &data->first_free_absolute_index, sizeof(data->first_free_absolute_index));
	hash = sim_digest_bytes(hash, &data->count, sizeof(data->count));
	hash = sim_digest_bytes(hash, &data->actual_count, sizeof(data->actual_count));
	hash = sim_digest_bytes(hash, &data->next_identifier, sizeof(data->next_identifier));
	for (index = 0; index < data->count; index++)
	{
		const byte *datum = (const byte *)data->data + index * data->size;

		if (!((const struct datum_header *)datum)->identifier)
			continue;
		hash = sim_digest_bytes(hash, &index, sizeof(index));
		hash = sim_digest_element(hash, allocation, 0, datum, data->size);
	}

	return hash;
}

/* the objects' pool, in the order the objects lie in it: a block is an object, whose header in the object array
points at it */
static sim_digest_hash sim_digest_memory_pool(
	sim_digest_hash hash,
	const char *allocation,
	const struct memory_pool *pool)
{
	const struct memory_pool_block *block;

	hash = sim_digest_bytes(hash, &pool->free_size, sizeof(pool->free_size));
	for (block = pool->first_block; block; block = block->next_block)
	{
		const struct object_header_datum *header = (const struct object_header_datum *)((const byte *)block->reference -
			offsetof(struct object_header_datum, datum));

		hash = sim_digest_bytes(hash, &block->size, sizeof(block->size));
		hash = sim_digest_element(hash, allocation, FLAG(header->type), block + 1, block->size - sizeof(*block));
	}

	return hash;
}

/* a cache's own numbers (its procedures and its pointer to its blocks are addresses) and its blocks */
static sim_digest_hash sim_digest_lruv_cache(
	sim_digest_hash hash,
	const char *allocation,
	const struct lruv_cache *cache)
{
	hash = sim_digest_bytes(hash, &cache->page_count,
		offsetof(struct lruv_cache, blocks) - offsetof(struct lruv_cache, page_count));

	return sim_digest_data_array(hash, allocation, cache->blocks);
}

/* ---------- the file */

static void sim_digest_write_name(
	FILE *file,
	const char *name)
{
	fputc(' ', file);
	for (; *name; name++)
		fputc(*name > ' ' && *name < 127 ? *name : '_', file);
}

/* the systems in the order of a tick's hashes; again when the game state gained one */
static void sim_digest_write_systems(
	FILE *file)
{
	void *address;
	char const *name;
	long index;

	fprintf(file, "systems random_seed random_seed_local");
	for (index = 0; game_state_port_allocation(index, &address, &name) != NONE; index++)
		sim_digest_write_name(file, name);
	fputc('\n', file);
}

static void sim_digest_write_tick(
	FILE *file)
{
	unsigned long seeds[2];
	void *address;
	char const *name;
	long index;
	short kind;

	input_replay_random_seeds(seeds, FALSE);
	fprintf(file, "%s %ld", input_replay_playing() ? "replay" : "play", game_time_get());
	for (index = 0; index < 2; index++)
		fprintf(file, " %016llx", sim_digest_bytes(SIM_DIGEST_SEED, &seeds[index], sizeof(seeds[index])));
	for (index = 0; (kind = game_state_port_allocation(index, &address, &name)) != NONE; index++)
	{
		sim_digest_hash hash = SIM_DIGEST_SEED;

		switch (kind)
		{
		case _game_state_allocation_data:
			hash = sim_digest_data_array(hash, name, address);
			break;
		case _game_state_allocation_memory_pool:
			hash = sim_digest_memory_pool(hash, name, address);
			break;
		case _game_state_allocation_lruv_cache:
			hash = sim_digest_lruv_cache(hash, name, address);
			break;
		}
		fprintf(file, " %016llx", hash);
	}
	fputc('\n', file);
	/* (a halt in the next tick still leaves this one) */
	fflush(file);
}

/* the end of a game tick (game_tick), before a replay sets the next tick's seeds */
void sim_digest_tick(
	void)
{
	static short enabled = NONE;
	static FILE *file;
	static long system_count = NONE;
	void *address;
	char const *name;
	long count;

	if (!enabled)
		return;
	if (enabled == NONE)
	{
		enabled = config_boolean("debug.sim_digest") != 0;
		if (!enabled)
			return;
		file = fopen("sim-digest.txt", "w");
		if (!file)
		{
			platform_log("debug.sim_digest: cannot write sim-digest.txt");
			enabled = FALSE;
			return;
		}
		platform_log("debug.sim_digest: a hash of the simulation each tick in sim-digest.txt");
		fprintf(file, "sim-digest 1 %s\n", guest_build_description());
	}
	for (count = 0; game_state_port_allocation(count, &address, &name) != NONE; count++)
		;
	if (count != system_count)
	{
		system_count = count;
		sim_digest_write_systems(file);
	}
	sim_digest_write_tick(file);
}
