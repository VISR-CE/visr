#ifndef TEXTURE_PLAN_CUSTOM_EDITION_H
#define TEXTURE_PLAN_CUSTOM_EDITION_H

#include <stddef.h>
#include <stdint.h>

#include "cache_file_formats.h"
#include "texture_policy.h"

/* Lists the textures of Custom Edition maps (cache version 609) that the upscaler could replace: their keys (as
texture_override_hash computes them when the game uploads each one), the policy's decision for each, and what the
results would take in the cache. It reads the maps and nothing else: no file is written and nothing is upscaled. */

struct texture_plan_entry
{
	struct texture_policy_decision decision;
	/* the upload reorders this texture's channels, which a replacement does not go through yet: do not upscale it */
	int held;
	uint64_t projected_bytes;       /* texture_cache_projected_entry, or 0 when nothing would be made */
};

struct texture_plan_summary
{
	uint32_t maps;
	uint32_t bitmaps;               /* counted once for each map that holds them */
	uint32_t keyed_bitmaps;
	size_t entries;                 /* unique keys */
	size_t upscaled, original, held;/* entries by outcome: they add up to entries */
	uint64_t projected_bytes;
};

struct texture_plan;

struct texture_plan *texture_plan_new(void);
void texture_plan_free(struct texture_plan *plan);

/* Adds one map. resource_maps are the shared bitmaps.map, sounds.map and loc.map, as custom_edition_cache_load takes
them. Returns 0, or nonzero with a reason in error: a map that fails partway leaves the bitmaps it already added, so
its plan is not complete and must not be used to remove anything. */
int texture_plan_add_map(struct texture_plan *plan, struct cache_file_source *map,
	struct resource_map *const resource_maps[NUMBER_OF_RESOURCE_MAP_TYPES], const char *map_name, char *error,
	size_t error_size);

/* The entries of every map added, sorted by hash, width and height. free() *out. Returns 0, or nonzero when out of
memory. */
int texture_plan_finish(struct texture_plan *plan, const struct texture_policy_table *table,
	struct texture_plan_entry **out, struct texture_plan_summary *summary);

#endif
