/* Apache-2.0. probe_config.h's PROBE_CONFIG_STRINGS: a listed key reads its value (a NULL value reads ""), any other
key its fallback (a NULL fallback reads ""), the copy stops at `size` with a NUL, and a zero size or NULL output writes
nothing. Built by tools/test_probe_config.py. */
#include "host_config.h"
#include "probe_config.h"

#include <stdio.h>
#include <string.h>

static const char *frame_source = "display";

static const char *flag = "true";

PROBE_CONFIG_STRINGS({"debug.listed", "force"}, {"display.frame_source", frame_source}, {"debug.null", NULL},
	{"debug.flag", flag}, {"debug.off", "false"})

static int failures;

static void expect(const char *name, const char *fallback, size_t size, const char *want)
{
	char out[16];

	memset(out, 'x', sizeof out);
	out[sizeof out - 1] = 0;
	host_config_string(name, fallback, out, size);
	if (strcmp(out, want))
	{
		fprintf(stderr, "probe_config_probe: %s (fallback %s, size %zu) read \"%s\", wanted \"%s\"\n", name,
			fallback ? fallback : "NULL", size, out, want);
		failures++;
	}
}

int main(void)
{
	expect("debug.listed", "other", sizeof(char[16]), "force");
	expect("debug.unlisted", "other", 16, "other");
	expect("debug.unlisted", NULL, 16, "");
	expect("debug.null", "other", 16, "");
	expect("display.frame_source", "x", 16, "display");
	frame_source = "timer";
	expect("display.frame_source", "x", 16, "timer");
	expect("debug.listed", "other", 3, "fo");
	expect("debug.listed", "other", 0, "xxxxxxxxxxxxxxx");
	host_config_string("debug.listed", "other", NULL, 16);
	/* the typed reader answers from the same list: "true" and "false", anything else (and no entry) the fallback */
	if (!host_config_boolean("debug.flag", 0) || host_config_boolean("debug.off", 1) || !host_config_boolean("debug.listed", 1) ||
		host_config_boolean("debug.listed", 0) || host_config_boolean("debug.unlisted", 0) || !host_config_boolean("debug.unlisted", 1))
	{
		fprintf(stderr, "probe_config_probe: host_config_boolean did not follow the listed strings\n");
		failures++;
	}
	flag = "false";
	if (host_config_boolean("debug.flag", 1))
	{
		fprintf(stderr, "probe_config_probe: host_config_boolean did not follow a changed value\n");
		failures++;
	}
	if (failures)
		return 1;
	puts("probe_config_probe: 10 checks passed");
	return 0;
}
