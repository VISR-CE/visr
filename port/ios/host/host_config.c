/* The few settings the host itself needs (theater mode's, host_theater.m),
read from config.toml in the data folder (the working directory). The game
owns the file: it writes every setting with its default and its description
(port/linux/src/port_config.c). The host parses it as the game does (tomlc17, after the game's folding of
repeated tables and keys, port/linux/src/port_config_text.h), and writes only the one boolean the
Settings app's switch sets (host_texture_settings.m), keeping every other line. */
#include "host_config.h"
#include "host.h"
#include "../../linux/src/port_graphics_modes.h"

#include <strings.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

#include "tomlc17.h"
#include "../../linux/src/port_config_text.h"
#include "../../linux/src/config_number_text.h"
#include "../../settings/setting_environment.h"

static int setting_environment_compare(const void *name, const void *row)
{
	return strcmp(name, ((const struct setting_environment *)row)->name);
}

/* the launch's environment (any launch, not only a benchmark suite's), which wins over the file as it does in the
game: the variable the game's own table names, and for one that counts only when it is set, NULL where the game
takes it for not set (config_environment_set) */
static const char *launch_value(const char *name)
{
	const struct setting_environment *setting = bsearch(name, setting_environments,
		sizeof(setting_environments) / sizeof(setting_environments[0]), sizeof(setting_environments[0]),
		setting_environment_compare);
	const char *text = setting ? getenv(setting->variable) : NULL;

	if (!text || setting->style == _setting_environment_value)
		return text;
	if (!text[0] || config_text_is_false(text))
		return NULL;
	return setting->style == _setting_environment_set_is_false ? "false" : text;
}

/* config.toml, parsed as the game parses it (tomlc17, after the same folding of repeated tables and keys:
port/linux/src/port_config_text.h), and kept until the file changes: the settings are read often, so each read
is a lookup, not a parse. A file that does not parse reads as absent, which is the game's defaults. */
static struct
{
	pthread_mutex_t lock;
	int loaded, present;
	struct timespec modified;
	off_t size;
	char *text;
	toml_result_t result;
} config_cache = { .lock = PTHREAD_MUTEX_INITIALIZER };

static void config_cache_drop(void)
{
	if (config_cache.present)
		toml_free(config_cache.result);
	free(config_cache.text);
	config_cache.text = NULL;
	config_cache.present = 0;
	config_cache.loaded = 0;
}

/* (the cache's lock is held) the parsed file, current with the file on disk, or NULL */
static const toml_datum_t *config_cache_table(void)
{
	struct stat info;
	FILE *file;
	char *text, *folded;

	if (stat("config.toml", &info))
	{
		config_cache_drop();
		return NULL;
	}
#ifdef __APPLE__
	struct timespec modified = info.st_mtimespec;
#else
	struct timespec modified = info.st_mtim;
#endif
	if (config_cache.loaded && config_cache.size == info.st_size &&
		config_cache.modified.tv_sec == modified.tv_sec && config_cache.modified.tv_nsec == modified.tv_nsec)
		return config_cache.present ? &config_cache.result.toptab : NULL;
	config_cache_drop();
	config_cache.loaded = 1;
	config_cache.size = info.st_size;
	config_cache.modified = modified;
	file = fopen("config.toml", "rb");
	if (!file)
		return NULL;
	text = malloc((size_t)info.st_size + 1);
	if (text)
	{
		size_t length = fread(text, 1, (size_t)info.st_size, file);

		text[length] = 0;
	}
	fclose(file);
	if (!text)
		return NULL;
	config_text_read(text, &config_cache.result, &folded, NULL);
	if (folded)
	{
		free(text);
		text = folded;
	}
	config_cache.text = text;
	if (!config_cache.result.ok)
	{
		toml_free(config_cache.result);
		return NULL;
	}
	config_cache.present = 1;
	return &config_cache.result.toptab;
}

enum config_kind { CONFIG_ABSENT, CONFIG_LAUNCH, CONFIG_STRING, CONFIG_NUMBER, CONFIG_INTEGER, CONFIG_BOOLEAN };

/* the value of section.key as text (a string unquoted, as the game holds it), with its kind; CONFIG_ABSENT when
the launch and config.toml do not give it, or give a table, array or date, which no setting is. *length (which may be
NULL) is the whole value's, past size - 1 when it did not fit */
static enum config_kind config_file_value(const char *name, char *value, size_t size, size_t *length)
{
	const char *launch = launch_value(name);
	const toml_datum_t *table;
	toml_datum_t datum;
	enum config_kind kind = CONFIG_ABSENT;
	int whole = 0;

	if (!strchr(name, '.'))
		return CONFIG_ABSENT;
	if (launch)
	{
		whole = snprintf(value, size, "%s", launch);
		if (length)
			*length = (size_t)whole;
		return CONFIG_LAUNCH;
	}
	pthread_mutex_lock(&config_cache.lock);
	table = config_cache_table();
	if (table)
	{
		datum = toml_seek(*table, name);
		switch (datum.type)
		{
		case TOML_STRING:
			whole = snprintf(value, size, "%s", datum.u.s);
			kind = CONFIG_STRING;
			break;
		case TOML_INT64:
			whole = snprintf(value, size, "%lld", (long long)datum.u.int64);
			kind = CONFIG_INTEGER;
			break;
		case TOML_FP64:
			whole = config_number_print(value, size, 17, datum.u.fp64);
			kind = CONFIG_NUMBER;
			break;
		case TOML_BOOLEAN:
			whole = snprintf(value, size, "%s", datum.u.boolean ? "true" : "false");
			kind = CONFIG_BOOLEAN;
			break;
		default:
			break;
		}
	}
	pthread_mutex_unlock(&config_cache.lock);
	if (length)
		*length = (size_t)whole;
	return kind;
}

static int (*profile_value)(const char *name, char *text, size_t size);
static int (*head_stereo)(void);

void host_config_set_head_stereo(int (*head)(void))
{
	head_stereo = head;
}

/* the graphics mode in force (display.graphics, port/linux/src/port_graphics_modes.h), as the game reads it:
Enhanced when unset or unknown, Classic for Hardcore in head-tracked stereo */
int host_config_graphics_mode(void)
{
	char text[64];
	const char *launch = launch_value("display.graphics");
	int mode;

	const char *suite = getenv("HALO_BENCHMARK_SUITE");

	if (launch)
		snprintf(text, sizeof(text), "%s", launch);
	/* (a benchmark suite measures Enhanced, the profile's mode, unless its environment names another) */
	/* (a value that is not a string is the game's wrong type: its default) */
	else if ((suite && *suite) || config_file_value("display.graphics", text, sizeof(text), NULL) != CONFIG_STRING)
		return GRAPHICS_MODE_ENHANCED;
	mode = graphics_mode_parse(text);
	/* (the head-stereo query reads settings, which ask for the graphics mode again: while it runs, answer without
	the head-stereo fallback instead of recursing until the stack ends) */
	static _Thread_local int in_head_query;
	int head = 0;
	if (head_stereo && !in_head_query)
	{
		in_head_query = 1;
		head = head_stereo();
		in_head_query = 0;
	}
	return graphics_mode_effective(mode < 0 ? GRAPHICS_MODE_ENHANCED : mode, head);
}

/* section.key's value text: the launch's environment, then the graphics mode where it replaces
the setting, then config.toml */
static enum config_kind config_value(const char *name, char *value, size_t size, size_t *length)
{
	const char *launch = launch_value(name), *mode;

	if (!launch && (mode = graphics_mode_value(host_config_graphics_mode(), name)))
	{
		size_t whole = (size_t)snprintf(value, size, "%s", mode);

		if (length)
			*length = whole;
		return CONFIG_LAUNCH;
	}
	return config_file_value(name, value, size, length);
}

void host_config_set_profile(int (*value)(const char *name, char *text, size_t size))
{
	profile_value = value;
}

int host_config_profile_installed(void)
{
	return profile_value != NULL;
}

double host_config_real(const char *name, double fallback)
{
	char value[64];

	enum config_kind kind = config_value(name, value, sizeof(value), NULL);

	/* (a string or true/false where a number belongs is the game's wrong type: the profile's value, then the fallback) */
	if (kind == CONFIG_NUMBER || kind == CONFIG_INTEGER || kind == CONFIG_LAUNCH)
		return config_number(value);
	if (profile_value && profile_value(name, value, sizeof(value)))
		return config_number(value);
	return fallback;
}

/* a value its reader has no room for is warned of, once a setting: cut short, it is another value */
static void warn_cut(const char *name, size_t length, size_t size)
{
	static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
	static char *warned[32];
	size_t index;

	pthread_mutex_lock(&lock);
	for (index = 0; index < sizeof(warned) / sizeof(warned[0]) && warned[index]; index++)
		if (!strcmp(warned[index], name))
			break;
	if (index < sizeof(warned) / sizeof(warned[0]) && !warned[index])
	{
		warned[index] = strdup(name);
		host_logf(HOST_LOG_WARN, "config: %s is %zu characters long and only its first %zu are used", name, length,
			size - 1);
	}
	pthread_mutex_unlock(&lock);
}

void host_config_string(const char *name, const char *fallback, char *out, size_t size)
{
	const char *launch = launch_value(name);
	size_t length = 0;

	if (launch)
	{
		/* (the launch's text may be quoted, as a hand-set variable is; the file's value is unquoted already) */
		length = strlen(launch);
		if (launch[0] == '"')
			length = strcspn(++launch, "\"");
		snprintf(out, size, "%.*s", (int)length, launch);
	}
	else if (config_value(name, out, size, &length) == CONFIG_ABSENT)
	{
		/* (a profile's string has no quotes) */
		if (!profile_value || !profile_value(name, out, size))
			snprintf(out, size, "%s", fallback);
		return;
	}
	if (length >= size)
		warn_cut(name, length, size);
}

/* a profile's value for a setting config.toml does not give (or gives as the wrong type), as text */
static int profile_text(const char *name, char *text, size_t size)
{
	return profile_value && profile_value(name, text, size);
}

int host_config_boolean(const char *name, int fallback)
{
	char value[64];
	enum config_kind kind = config_value(name, value, sizeof(value), NULL);

	if (kind == CONFIG_BOOLEAN)
		return !strcmp(value, "true");
	if (kind == CONFIG_LAUNCH)
		return !config_text_is_false(value);
	/* (a number or string where true/false belongs is the wrong type, as the game counts it: the profile's value) */
	if (profile_text(name, value, sizeof(value)))
		return !config_text_is_false(value);
	return fallback;
}

long host_config_integer(const char *name, long fallback)
{
	char value[64];
	enum config_kind kind = config_value(name, value, sizeof(value), NULL);

	/* (a real where a whole number belongs is the game's wrong type) */
	if (kind == CONFIG_INTEGER || kind == CONFIG_LAUNCH)
		return atol(value);
	if (profile_text(name, value, sizeof(value)))
		return atol(value);
	return fallback;
}

/* the guest's config.toml read-modify-write takes the same lock as this host's writes (port_config_text.h): the guest's
libc has no flock, so it asks for it here */
int host_config_file_lock(const char *path)
{
	return config_file_lock(path);
}

void host_config_file_unlock(int descriptor)
{
	config_file_unlock(descriptor);
}

int host_config_write_boolean(const char *name, int value)
{
	int written;

	if (!strchr(name, '.'))
		return 0;
	if (getenv("HALO_BENCHMARK_SUITE") && *getenv("HALO_BENCHMARK_SUITE"))
		return 0;   /* a benchmark suite leaves config.toml alone */
	/* (the game's read-modify-write: under the file lock, the key set as TOML spells it, refused if the file would
	read differently, and saved whole) */
	written = config_update_setting("config.toml", name, value ? "true" : "false", NULL);
	pthread_mutex_lock(&config_cache.lock);
	config_cache_drop();   /* (a rewrite within the clock's tick of the last read) */
	pthread_mutex_unlock(&config_cache.lock);
	return written;
}
