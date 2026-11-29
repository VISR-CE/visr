/* Apache-2.0. A probe's host_config_string that sets a few keys: each listed key reads its value, every other key its
fallback, as the shared default in host_stubs.c does. One probe writes, at file scope,

	PROBE_CONFIG_STRINGS({"debug.texture_astc", "force"})

and a value may be a variable the probe changes between cases ({"display.frame_source", frame_source}). */
#ifndef PROBE_CONFIG_H
#define PROBE_CONFIG_H

#include <stdio.h>
#include <string.h>

struct probe_config_string
{
	const char *name;
	const char *value;
};

static inline void probe_config_string_read(const struct probe_config_string *strings, size_t count,
	const char *name, const char *fallback, char *out, size_t size)
{
	const char *value = fallback ? fallback : "";

	for (size_t index = 0; index < count; index++)
	{
		if (!strcmp(name, strings[index].name))
		{
			value = strings[index].value ? strings[index].value : "";
			break;
		}
	}
	if (out && size)
		snprintf(out, size, "%s", value);
}

/* fake: the listed keys read the probe's values, every other key its fallback */
#define PROBE_CONFIG_STRINGS(...) \
	void host_config_string(const char *name, const char *fallback, char *out, size_t size) \
	{ \
		const struct probe_config_string strings[] = {__VA_ARGS__}; \
		probe_config_string_read(strings, sizeof strings / sizeof *strings, name, fallback, out, size); \
	}

#endif
