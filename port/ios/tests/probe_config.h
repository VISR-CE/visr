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

/* a listed key as a boolean: "true" or "false" is that, any other value (or no entry) the fallback, as the typed reader
host_config_boolean answers where the setting is not a TOML boolean */
static inline int probe_config_boolean_read(const struct probe_config_string *strings, size_t count, const char *name,
	int fallback)
{
	for (size_t index = 0; index < count; index++)
	{
		if (!strcmp(name, strings[index].name) && strings[index].value)
		{
			if (!strcmp(strings[index].value, "true"))
				return 1;
			if (!strcmp(strings[index].value, "false"))
				return 0;
		}
	}
	return fallback;
}

/* fake: the listed keys read the probe's values, every other key its fallback; the same list answers the typed boolean
reader the production code uses for a boolean setting, so a probe's "true" reaches it as well as a string read */
#define PROBE_CONFIG_STRINGS(...) \
	int host_config_boolean(const char *name, int fallback) \
	{ \
		const struct probe_config_string strings[] = {__VA_ARGS__}; \
		return probe_config_boolean_read(strings, sizeof strings / sizeof *strings, name, fallback); \
	} \
	void host_config_string(const char *name, const char *fallback, char *out, size_t size) \
	{ \
		const struct probe_config_string strings[] = {__VA_ARGS__}; \
		probe_config_string_read(strings, sizeof strings / sizeof *strings, name, fallback, out, size); \
	}

#endif
