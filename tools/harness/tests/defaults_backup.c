/* The probe for tools/test_tvos_defaults_backup.py: port/runtime/defaults_backup.c against a store kept in a file.

   probe DATA_ROOT save STORE LIMIT [OTHERS]   the app's other defaults take OTHERS bytes (0); prints files= left_out= bytes= stored= status=
   probe DATA_ROOT restore STORE      prints files= status=
   probe DATA_ROOT removing FOLDER    the folder is about to be removed; prints status=
   The module's log lines go to stderr, one per line. */
#include "defaults_backup.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int store_get(void *context, unsigned char **data, size_t *size) {
	FILE *file = fopen(context, "rb");
	long length;
	if (!file)
		return 0;
	fseek(file, 0, SEEK_END);
	length = ftell(file);
	fseek(file, 0, SEEK_SET);
	*data = malloc(length ? (size_t)length : 1);
	*size = (size_t)length;
	if (!*data || fread(*data, 1, *size, file) != *size) {
		fclose(file);
		free(*data);
		*data = NULL;
		return 0;
	}
	fclose(file);
	return 1;
}

static size_t others; /* the app's other defaults, in bytes */

/* the host's own rule (defaults_backup_room) */
static size_t store_room(void *context, size_t stored) {
	(void)context;
	return defaults_backup_room(others, stored);
}

static int store_set(void *context, const unsigned char *data, size_t size) {
	unsigned char *stored = NULL;
	size_t stored_size = 0;
	if (store_get(context, &stored, &stored_size))
		free(stored);
	if (size > store_room(context, stored_size))
		return -1;
	FILE *file = fopen(context, "wb");
	if (!file)
		return -1;
	int ok = fwrite(data, 1, size, file) == size;
	return fclose(file) == 0 && ok ? 0 : -1;
}

static void store_log(void *context, const char *message) {
	(void)context;
	fprintf(stderr, "%s\n", message);
}

int main(int argc, char **argv) {
	defaults_backup_summary summary = {0};
	if (argc == 3 && !strcmp(argv[2], "limit")) {
		printf("limit=%u system_limit=%u system_stored=%u\n", (unsigned)DEFAULTS_BACKUP_LIMIT,
		       (unsigned)DEFAULTS_BACKUP_SYSTEM_LIMIT, (unsigned)DEFAULTS_BACKUP_SYSTEM_STORED);
		return 0;
	}
	if (argc < 4)
		return 2;
	if (!strcmp(argv[2], "removing")) {
		printf("status=%d\n", defaults_backup_removing(argv[1], argv[3]));
		return 0;
	}
	defaults_backup_store store = {argv[3], store_get, store_set, store_log, store_room};
	if (!strcmp(argv[2], "save") && (argc == 5 || argc == 6)) {
		others = argc == 6 ? strtoul(argv[5], NULL, 10) : 0;
		int status = defaults_backup_save(argv[1], &store, strtoul(argv[4], NULL, 10), &summary);
		printf("files=%d left_out=%d bytes=%zu stored=%d kept=%d status=%d\n", summary.files,
		       summary.units_left_out, summary.bytes, summary.stored, summary.kept_previous, status);
		return 0;
	}
	if (!strcmp(argv[2], "restore")) {
		int status = defaults_backup_restore(argv[1], &store, &summary);
		printf("files=%d failed=%d status=%d\n", summary.files, summary.failed, status);
		return 0;
	}
	return 2;
}
