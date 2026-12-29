/* Prints the texture upscaling plan of Custom Edition maps: texture_plan_probe RESOURCE_MAPS_DIR MAP...
One line per key (hash width height result kind scale held projected-bytes), then the totals. A map that cannot be
planned is named on stderr and makes the exit status 1; the others are still planned. */
#include "texture_plan_custom_edition.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

struct stdio_source { FILE *file; struct cache_file_source source; };

static int stdio_read(void *context, uint32_t offset, uint32_t size, void *buffer)
{
	FILE *file = context;

	return fseek(file, (long)offset, SEEK_SET) == 0 && fread(buffer, 1, size, file) == size;
}

static int source_open(struct stdio_source *source, const char *path)
{
	long size;

	if (!(source->file = fopen(path, "rb")))
		return 0;
	if (fseek(source->file, 0, SEEK_END) || (size = ftell(source->file)) < 0 || size > INT32_MAX)
	{
		fclose(source->file);
		source->file = NULL;
		return 0;
	}
	source->source.context = source->file;
	source->source.read = stdio_read;
	source->source.size = (uint32_t)size;
	return 1;
}

int main(int argc, char **argv)
{
	static const char *const names[NUMBER_OF_RESOURCE_MAP_TYPES] = {
		[_resource_map_bitmaps] = "bitmaps.map", [_resource_map_sounds] = "sounds.map",
		[_resource_map_locale] = "loc.map" };
	struct stdio_source files[NUMBER_OF_RESOURCE_MAP_TYPES] = { 0 };
	struct resource_map maps[NUMBER_OF_RESOURCE_MAP_TYPES];
	struct resource_map *opened[NUMBER_OF_RESOURCE_MAP_TYPES] = { 0 };
	struct texture_plan *plan = texture_plan_new();
	struct texture_plan_entry *entries = NULL;
	struct texture_plan_summary summary;
	int failed = 0, i;
	size_t j;

	if (argc < 3 || !plan)
		return 2;
	for (i = 0; i < NUMBER_OF_RESOURCE_MAP_TYPES; i++)
	{
		char path[4096];

		if (!names[i])
			continue;
		snprintf(path, sizeof(path), "%s/%s", argv[1], names[i]);
		if (source_open(&files[i], path) &&
			resource_map_open(&files[i].source, i, &maps[i]) == _cache_file_status_ok)
			opened[i] = &maps[i];
	}
	for (i = 2; i < argc; i++)
	{
		struct stdio_source map = { 0 };
		char error[256] = "cannot be opened", name[64];
		const char *slash = strrchr(argv[i], '/');
		clock_t start = clock();
		int bad = 1;

		snprintf(name, sizeof(name), "%s", slash ? slash + 1 : argv[i]);
		if (strrchr(name, '.'))
			*strrchr(name, '.') = 0;
		if (source_open(&map, argv[i]))
		{
			bad = texture_plan_add_map(plan, &map.source, opened, name, error, sizeof(error));
			fclose(map.file);
		}
		if (bad)
			fprintf(stderr, "%s: %s\n", name, error);
		else
			fprintf(stderr, "%s: %.0f ms\n", name, (double)(clock() - start) * 1000 / CLOCKS_PER_SEC);
		failed |= bad;
	}
	if (texture_plan_finish(plan, &texture_policy_embedded, &entries, &summary))
	{
		fprintf(stderr, "the plan failed\n");
		failed = 1;
	}
	else
	{
		for (j = 0; j < summary.entries; j++)
		{
			const struct texture_policy_decision *d = &entries[j].decision;

			printf("%016llx %u %u %s %s %u %d %llu\n", (unsigned long long)d->hash, d->width, d->height,
				texture_policy_result_name(d->result), texture_policy_kind_name(d->kind), d->scale, entries[j].held,
				(unsigned long long)entries[j].projected_bytes);
		}
		printf("maps %u bitmaps %u keyed %u entries %zu upscaled %zu original %zu held %zu projected %llu\n",
			summary.maps, summary.bitmaps, summary.keyed_bitmaps, summary.entries, summary.upscaled, summary.original,
			summary.held, (unsigned long long)summary.projected_bytes);
	}
	free(entries);
	texture_plan_free(plan);
	for (i = 0; i < NUMBER_OF_RESOURCE_MAP_TYPES; i++)
	{
		if (opened[i])
			resource_map_close(opened[i]);
		if (files[i].file)
			fclose(files[i].file);
	}
	return failed;
}
