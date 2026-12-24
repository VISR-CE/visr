/* Runs the desktop builds' disc image reader (port/linux/src/xiso.c): linux_xiso_probe IMAGE DESTINATION. */
#include "../../linux/src/xiso.h"
#include <stdio.h>
#include <stdlib.h>

static void progress(void *context, const char *file, unsigned long long done, unsigned long long total) {
	(void)context; (void)file;
	if (done > total) abort();
}
int main(int argc, char **argv) {
	char error[1024] = {0};
	int ok;
	if (argc != 3) return 2;
	ok = xiso_extract_maps(argv[1], argv[2], progress, NULL, error, sizeof(error));
	printf("%s: %s\n", ok ? "OK" : "ERROR", ok ? "maps copied" : error);
	return ok ? 0 : 1;
}
