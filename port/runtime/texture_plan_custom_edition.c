#include "texture_plan_custom_edition.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "texture_cache.h"
#include "texture_override.h"
#include "texture_record.h"

/* a bitmap element in a tag cache: where its pixels are */
#define ELEMENT_FLAGS 0x0E
#define ELEMENT_PIXELS_OFFSET 0x18
#define ELEMENT_PIXELS_SIZE 0x1C

#define FLAG_POWER_OF_TWO 0x1u
#define FLAG_COMPRESSED 0x2u
#define FLAG_LINEAR 0x10u
#define FLAG_EXTERNAL 0x100u        /* the pixels are in bitmaps.map */

struct texture_plan
{
	struct texture_policy_catalog *catalog;
	struct texture_policy_key *held;
	size_t held_count, held_capacity;
	uint32_t maps, bitmaps, keyed_bitmaps;
};

/* what one map's callbacks share */
struct map_reader
{
	struct texture_plan *plan;
	struct cache_file_source *map, *bitmaps;
	unsigned char *pixels, *swizzled;
	size_t pixels_capacity, swizzled_capacity;
	int out_of_memory;
};

struct texture_plan *texture_plan_new(void)
{
	struct texture_plan *plan = calloc(1, sizeof(*plan));

	if (plan && !(plan->catalog = texture_policy_catalog_new()))
	{
		free(plan);
		plan = NULL;
	}
	return plan;
}

void texture_plan_free(struct texture_plan *plan)
{
	if (!plan)
		return;
	texture_policy_catalog_free(plan->catalog);
	free(plan->held);
	free(plan);
}

static uint32_t read_u32(const unsigned char *bytes)
{
	return bytes[0] | (uint32_t)bytes[1] << 8 | (uint32_t)bytes[2] << 16 | (uint32_t)bytes[3] << 24;
}

static int reserve(unsigned char **buffer, size_t *capacity, size_t size)
{
	unsigned char *grown;

	if (size <= *capacity)
		return 1;
	if (!(grown = realloc(*buffer, size)))
		return 0;
	*buffer = grown;
	*capacity = size;
	return 1;
}

static int is_dxt(int format)
{
	return format == 14 || format == 15 || format == 16;
}

/* Level 0 as it is in memory when the game uploads it. Compressed pixels are as the file has them. Custom Edition
keeps the others in rows, and the game swizzles them on arrival (custom_edition_bitmap_swizzle). NULL means no key:
the pixels are not all there, or the bitmap is one the game would not swizzle. */
static const unsigned char *plan_level0(void *context, const unsigned char *element,
	const struct texture_policy_bitmap *bitmap, size_t *bytes)
{
	struct map_reader *reader = context;
	const unsigned flags = element[ELEMENT_FLAGS] | (unsigned)element[ELEMENT_FLAGS + 1] << 8;
	const struct cache_file_source *source = flags & FLAG_EXTERNAL ? reader->bitmaps : reader->map;
	const uint32_t offset = read_u32(element + ELEMENT_PIXELS_OFFSET);
	const uint32_t width = bitmap->width, height = bitmap->height;
	size_t texel, x, y;

	if (!width || !height || width > INT16_MAX || height > INT16_MAX)
		return NULL;
	if (!!(flags & FLAG_COMPRESSED) != is_dxt(bitmap->format) || flags & FLAG_LINEAR)
		return NULL;
	if (!(flags & FLAG_COMPRESSED) &&
		(!(flags & FLAG_POWER_OF_TWO) || width & (width - 1) || height & (height - 1)))
		return NULL;
	if (!source || *bytes > read_u32(element + ELEMENT_PIXELS_SIZE) || offset > source->size ||
		*bytes > source->size - offset)
		return NULL;
	if (!reserve(&reader->pixels, &reader->pixels_capacity, *bytes))
	{
		reader->out_of_memory = 1;
		return NULL;
	}
	if (!source->read(source->context, offset, (uint32_t)*bytes, reader->pixels))
		return NULL;
	if (flags & FLAG_COMPRESSED)
		return reader->pixels;
	if (!reserve(&reader->swizzled, &reader->swizzled_capacity, *bytes))
	{
		reader->out_of_memory = 1;
		return NULL;
	}
	texel = *bytes / ((size_t)width * height);
	for (y = 0; y < height; y++)
		for (x = 0; x < width; x++)
			memcpy(reader->swizzled + texture_override_swizzled((unsigned)x, (unsigned)y, width, height) * texel,
				reader->pixels + (y * width + x) * texel, texel);
	return reader->swizzled;
}

/* The game changes the channel order of these when it uploads them, after the key is taken: a model's multipurpose
map, and the meters of the HUD. Which of a HUD's bitmaps are meters is not known here, so all of them are held. */
static int reordered_at_upload(const struct texture_policy_bitmap *bitmap)
{
	size_t i;

	for (i = 0; i < (size_t)bitmap->ref_count; i++)
	{
		const struct texture_policy_reference *ref = &bitmap->refs[i];

		if (!strcmp(ref->slot, "model.multipurpose") || !strcmp(ref->group, "unhi") || !strcmp(ref->group, "wphi"))
			return 1;
	}
	return 0;
}

static int plan_visit(void *context, const struct texture_policy_bitmap *bitmap)
{
	struct map_reader *reader = context;
	struct texture_plan *plan = reader->plan;

	if (reader->out_of_memory)
		return 1;
	plan->bitmaps++;
	if (!bitmap->has_hash)
		return 0;
	plan->keyed_bitmaps++;
	if (!reordered_at_upload(bitmap))
		return 0;
	if (plan->held_count == plan->held_capacity)
	{
		size_t capacity = plan->held_capacity ? plan->held_capacity * 2 : 256;
		struct texture_policy_key *grown = realloc(plan->held, capacity * sizeof(*grown));

		if (!grown)
			return 1;
		plan->held = grown;
		plan->held_capacity = capacity;
	}
	plan->held[plan->held_count].hash = bitmap->hash;
	plan->held[plan->held_count].width = bitmap->width;
	plan->held[plan->held_count].height = bitmap->height;
	plan->held_count++;
	return 0;
}

int texture_plan_add_map(struct texture_plan *plan, struct cache_file_source *map,
	struct resource_map *const resource_maps[NUMBER_OF_RESOURCE_MAP_TYPES], const char *map_name, char *error,
	size_t error_size)
{
	struct map_reader reader = { plan, map, NULL, NULL, NULL, 0, 0, 0 };
	struct texture_policy_tag_data tags;
	struct custom_edition_load_report load;
	struct custom_edition_conversion_report conversion;
	enum cache_file_status status;
	unsigned char *tag_cache = calloc(1, CUSTOM_EDITION_TAG_CACHE_BYTES);
	int result = 1;

	if (!tag_cache)
	{
		snprintf(error, error_size, "out of memory");
		return 1;
	}
	if (resource_maps[_resource_map_bitmaps])
		reader.bitmaps = resource_maps[_resource_map_bitmaps]->source;
	/* The same two steps the game takes: the conversion makes some bitmaps linear, which then have no key. */
	status = custom_edition_cache_load(map, resource_maps, tag_cache, CUSTOM_EDITION_TAG_CACHE_BYTES, &load);
	if (status == _cache_file_status_ok)
		status = custom_edition_cache_convert(tag_cache, load.tag_cache_bytes, map_name, &conversion);
	if (status != _cache_file_status_ok)
		snprintf(error, error_size, "%s", cache_file_status_describe(status));
	else
	{
		memset(&tags, 0, sizeof(tags));
		tags.data = tag_cache;
		tags.size = load.tag_cache_bytes;
		tags.base = (uint32_t)CUSTOM_EDITION_TAG_CACHE_ADDRESS;
		tags.region = load.tag_cache_bytes;
		tags.level0 = plan_level0;
		tags.visit = plan_visit;
		tags.context = &reader;
		result = texture_policy_add_tag_data(plan->catalog, &tags, error, error_size);
		if (!result)
			plan->maps++;
	}
	free(reader.pixels);
	free(reader.swizzled);
	free(tag_cache);
	return result;
}

static int compare_keys(const void *a, const void *b)
{
	const struct texture_policy_key *x = a, *y = b;

	if (x->hash != y->hash)
		return x->hash < y->hash ? -1 : 1;
	if (x->width != y->width)
		return x->width < y->width ? -1 : 1;
	return x->height < y->height ? -1 : x->height > y->height;
}

int texture_plan_finish(struct texture_plan *plan, const struct texture_policy_table *table,
	struct texture_plan_entry **out, struct texture_plan_summary *summary)
{
	struct texture_policy_decision *decisions = NULL;
	struct texture_plan_entry *entries;
	size_t count, i;

	*out = NULL;
	memset(summary, 0, sizeof(*summary));
	count = texture_policy_classify(plan->catalog, table, &decisions, NULL, NULL);
	if (!decisions && plan->keyed_bitmaps)
		return 1;
	entries = calloc(count ? count : 1, sizeof(*entries));
	if (!entries)
	{
		free(decisions);
		return 1;
	}
	if (plan->held_count)
		qsort(plan->held, plan->held_count, sizeof(*plan->held), compare_keys);
	for (i = 0; i < count; i++)
	{
		struct texture_policy_key key;

		memset(&key, 0, sizeof(key));
		key.hash = decisions[i].hash;
		key.width = decisions[i].width;
		key.height = decisions[i].height;
		/* Alpha is not known without reading the pixels, so three channels: the total can be high, not low. */
		if (!texture_cache_upscale_fits(&decisions[i], 3, TEXTURE_RECORD_MAXIMUM_DIMENSION))
		{
			decisions[i].result = TEXTURE_POLICY_ORIGINAL;
			decisions[i].scale = 1;
		}
		entries[i].decision = decisions[i];
		if (decisions[i].result == TEXTURE_POLICY_ORIGINAL)
			summary->original++;
		else if (plan->held_count &&
			bsearch(&key, plan->held, plan->held_count, sizeof(*plan->held), compare_keys))
		{
			entries[i].held = 1;
			summary->held++;
		}
		else
		{
			entries[i].projected_bytes = texture_cache_projected_entry(&decisions[i]);
			summary->upscaled++;
			summary->projected_bytes += entries[i].projected_bytes;
		}
	}
	free(decisions);
	summary->maps = plan->maps;
	summary->bitmaps = plan->bitmaps;
	summary->keyed_bitmaps = plan->keyed_bitmaps;
	summary->entries = count;
	*out = entries;
	return 0;
}
