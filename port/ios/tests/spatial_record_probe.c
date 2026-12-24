/* The pose recording keeps game and draw samples in independent replay order. */
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "../host/host_spatial_record.c"
#include "test_tmpdir.h"


int main(void)
{
	char folder[PATH_MAX], name[PATH_MAX];
	char path[PATH_MAX + sizeof(".poses")];
	struct halo_spatial_sample game = {0}, draw = {0}, read = {0};

	assert(test_mkdtemp(folder, sizeof(folder), "visr-spatial-record"));
	/* a path past 256 characters is a name like any other (bug class: a value cut short without a word) */
	snprintf(name, sizeof(name), "%s/%0200d", folder, 0);
	assert(!mkdir(name, 0700));
	snprintf(name, sizeof(name), "%s/%0200d/%0100d", folder, 0, 0);
	snprintf(path, sizeof(path), "%s.poses", name);
	game.reason = HALO_SPATIAL_READY;
	game.hands[1].held = 1;
	draw.head_yaw = 0.5f;
	/* a name longer than a path can be opens no file under a cut name */
	{
		static char longest[2 * PATH_MAX];

		memset(longest, 'a', sizeof(longest) - 1);
		host_spatial_record_start(longest);
		assert(!record_file && !host_spatial_replay_start(longest));
	}
	host_spatial_record_start(name);
	assert(record_file);
	host_spatial_record_write(HALO_SPATIAL_SAMPLE_GAME, &game);
	host_spatial_record_write(HALO_SPATIAL_SAMPLE_DRAW, &draw);
	host_spatial_record_write(HALO_SPATIAL_SAMPLE_GAME, &game);
	fclose(record_file);
	record_file = NULL;
	assert(host_spatial_replay_start(name));
	assert(host_spatial_replay_next(HALO_SPATIAL_SAMPLE_DRAW, &read));
	assert(read.head_yaw == 0.5f && read.synthetic == 2);
	assert(host_spatial_replay_next(HALO_SPATIAL_SAMPLE_GAME, &read));
	assert(read.hands[1].held == 1 && read.synthetic == 2);
	assert(host_spatial_replay_next(HALO_SPATIAL_SAMPLE_GAME, &read));
	assert(host_spatial_replay_next(HALO_SPATIAL_SAMPLE_GAME, &read));
	assert(read.hands[1].held == 1);
	unlink(path);
	return 0;
}
