/* The host's replacement of a file (host_save_replace_file, port/runtime/save_writer.c, tested by save_writer_probe.c) for
the probes that include port_config.c as the iOS guest: the config's save goes through it. */
#pragma once
#include <stdio.h>
#include <stdlib.h>

/* fake: a temporary file beside the target, renamed over it; no sync, which these probes do not look at */
int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size)
{
	char temporary[1200];
	FILE *file;
	int written;

	(void)session_path;
	snprintf(temporary, sizeof(temporary), "%s.fake-new", target_path);
	file = fopen(temporary, "wb");
	if (!file)
		return 0;
	written = fwrite(data, 1, size, file) == size;
	written = fclose(file) == 0 && written;
	if (!written || rename(temporary, target_path))
	{
		remove(temporary);
		return 0;
	}
	return 1;
}

/* a lock the probe counts: no other process writes the probes' config.toml, so nothing waits, but every lock the
code takes must be given back (an early return that skipped the unlock leaves the count above zero) */
static int config_fake_locks_held;

/* fake: hands out the one lock descriptor, counted */
int host_config_file_lock(const char *path)
{
	(void)path;
	config_fake_locks_held++;
	return 7;
}

/* fake: gives the lock back; a descriptor that is not the one handed out is a bug in the caller */
void host_config_file_unlock(int descriptor)
{
	if (descriptor < 0)
		return;   /* (nothing was locked: a run that writes nothing, a benchmark suite) */
	if (descriptor != 7 || config_fake_locks_held <= 0)
	{
		fprintf(stderr, "config_save_fake: unlock of %d with %d locks held\n", descriptor, config_fake_locks_held);
		abort();
	}
	config_fake_locks_held--;
}
