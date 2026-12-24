/* The host's replacement of a file (host_save_replace_file, port/runtime/save_writer.c, tested by save_writer_probe.c) for
the probes that include port_config.c as the iOS guest: the config's save goes through it. */
#pragma once
#include <stdio.h>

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

/* fake: no other process writes the probes' config.toml, so no lock is taken */
int host_config_file_lock(const char *path)
{
	(void)path;
	return -1;
}

/* fake: nothing was locked */
void host_config_file_unlock(int descriptor)
{
	(void)descriptor;
}
