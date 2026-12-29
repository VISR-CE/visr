/* config.toml has two readers in one process: the game (port/linux/src/port_config.c, the real file) and the app's
host (port/ios/host/host_config.c). Every registered setting, read by the host as the type the game registers, has
the value the game gives it, or is missing from both. One difference is meant: the host gives a value of another type
as it is (host_config_string gives mode = 3 as "3"), where the game reports it and keeps the default. Checked over a
list of odd files and over seeded random edits of a file that sets every setting. host_config_toml_probe.c says what
single forms mean; this one only says that the two agree, so a setting, a form or a repair added to one reader alone
fails here. The same goes for the launch's environment, which wins over the file in both. */
#include <assert.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "host_config.h"
#include "test_tmpdir.h"

/* the app around the two readers: no device profile, no other game, no log */
#define __HALO_LINUX_PLATFORM_H
void platform_log(const char *format, ...) { (void)format; }
void host_logf(const char *format, ...) { (void)format; }
int host_external_active(void) { return 0; }
int host_device_profile_pending(char *values, unsigned long size, char *tier, unsigned long tier_size)
{ (void)values; (void)size; (void)tier; (void)tier_size; return 0; }
void host_device_profile_applied(int a, int b, int c, int d, int e) { (void)a; (void)b; (void)c; (void)d; (void)e; }
int host_save_replace_file(const char *root, const char *path, const void *data, unsigned int size)
{ (void)root; (void)path; (void)data; (void)size; assert(!"this probe only reads"); return 0; }

#include "port_config.c"

enum { VALUE_MAX = 8192, FUZZ_FILES = 600 };

static long files, parsed, values, other_types, launched, disagreements;

static void write_file(const char *text, size_t size)
{
	/* the host keeps what it read until the file's time or size changes */
	struct timespec times[2] = { { 1000000 + files, 0 }, { 1000000 + files, 0 } };
	FILE *file = fopen("config.toml", "wb");

	assert(file && fwrite(text, 1, size, file) == size && fclose(file) == 0);
	assert(utimensat(AT_FDCWD, "config.toml", times, 0) == 0);
}

/* a value the game holds, as text */
static void value_text(const struct config_setting *setting, const struct config_value *value, char *text)
{
	switch (setting->type)
	{
	case _config_boolean: snprintf(text, VALUE_MAX, "%d", value->boolean != 0); break;
	case _config_integer: snprintf(text, VALUE_MAX, "%ld", (long)value->integer); break;
	case _config_real: snprintf(text, VALUE_MAX, "%.9g", (float)value->real); break;
	default: snprintf(text, VALUE_MAX, "%s", value->string); break;
	}
}

/* the setting as the game reads it; 0 when the file does not give it one */
static int game_value(const struct config_setting *setting, toml_result_t *tree, char *text)
{
	struct config_value value = { 0 };

	if (!tree->ok || !config_set_from_file(&value, setting, tree->toptab))
		return 0;
	value_text(setting, &value, text);
	free(value.string);
	return 1;
}

/* the same from the host, which returns its caller's fallback for a missing setting: two fallbacks tell */
static int host_value(const struct config_setting *setting, char *text)
{
	char other[VALUE_MAX];

	switch (setting->type)
	{
	case _config_boolean:
		snprintf(text, VALUE_MAX, "%d", host_config_boolean(setting->name, 0) != 0);
		snprintf(other, sizeof(other), "%d", host_config_boolean(setting->name, 1) != 0);
		break;
	case _config_integer:
		snprintf(text, VALUE_MAX, "%ld", (long)host_config_integer(setting->name, -98765));
		snprintf(other, sizeof(other), "%ld", (long)host_config_integer(setting->name, -98766));
		break;
	case _config_real:
		snprintf(text, VALUE_MAX, "%.9g", (float)host_config_real(setting->name, -98765.0));
		snprintf(other, sizeof(other), "%.9g", (float)host_config_real(setting->name, -98766.0));
		break;
	default:
		host_config_string(setting->name, "\001", text, VALUE_MAX);
		host_config_string(setting->name, "\002", other, sizeof(other));
		break;
	}
	return !strcmp(text, other);
}

/* names the game has no setting for, which the host reads from a table two deep */
static const struct config_setting nested_settings[] = {
	{ .name = "variable.display.screen_width", .type = _config_integer },
	{ .name = "variable.display.lod_scale", .type = _config_real },
	{ .name = "variable.display.vsync", .type = _config_boolean },
	{ .name = "variable.display.mode", .type = _config_string },
};
#define NESTED_SETTINGS (int)(sizeof(nested_settings) / sizeof(nested_settings[0]))

static void compare(const char *label, const char *text, size_t size)
{
	toml_result_t tree;
	char *folded = NULL, *read;
	size_t read_size;
	int index;

	files++;
	write_file(text, size);
	read = config_read_file("config.toml", &read_size);
	assert(read);
	config_text_read(read, &tree, &folded, NULL);
	parsed += tree.ok;
	for (index = 0; index < NUMBER_OF_CONFIG_SETTINGS + NESTED_SETTINGS; index++)
	{
		const struct config_setting *setting = index < NUMBER_OF_CONFIG_SETTINGS ? &config_settings[index] :
			&nested_settings[index - NUMBER_OF_CONFIG_SETTINGS];
		char game[VALUE_MAX] = "", host[VALUE_MAX] = "";
		int in_game = game_value(setting, &tree, game);
		int in_host = host_value(setting, host);

		values += in_game;
		if (in_game == in_host && (!in_game || !strcmp(game, host)))
			continue;
		if (in_host && !in_game && tree.ok && toml_seek(tree.toptab, setting->name).type != TOML_UNKNOWN)
		{
			other_types++;
			continue;
		}
		if (disagreements++ < 10)
			fprintf(stderr, "%s: %s: the game has %s%.80s, the host %s%.80s\n", label, setting->name,
				in_game ? "" : "nothing", game, in_host ? "" : "nothing", in_host ? host : "");
	}
	toml_free(tree);
	free(folded);
	free(read);
}

/* the setting with the launch's environment over a file: the variable the game names, and what it takes for not set */
static void compare_launch(int which, toml_result_t *tree)
{
	const struct config_setting *setting = &config_settings[which];
	const char *variable = getenv(setting->environment);
	char game[VALUE_MAX] = "", host[VALUE_MAX] = "";
	int in_game, in_host;

	config_values[which] = (struct config_value){ 0 };
	config_states[which].source = _source_default;
	config_set_from_environment(which);
	in_game = config_states[which].source == _source_environment;
	if (in_game)
	{
		value_text(setting, &config_values[which], game);
		launched++;
	}
	else
		in_game = game_value(setting, tree, game);
	in_host = host_value(setting, host);
	if (in_game == in_host && (!in_game || !strcmp(game, host)))
		return;
	if (disagreements++ < 40)
		fprintf(stderr, "%s='%s': %s: the game has %s%.80s, the host %s%.80s\n", setting->environment, variable ? variable : "",
			setting->name, in_game ? "" : "nothing", game, in_host ? "" : "nothing", in_host ? host : "");
}

/* the graphics mode sets other settings for the host before the game has applied it (host_graphics_mode_value) */
static int launch_compared(int which)
{
	return config_settings[which].environment && strcmp(config_settings[which].name, "display.graphics");
}

/* every setting's variable over a file that gives every setting: each alone, with a value and with the two that a
variable which only counts when set takes for not set, then all at once with a value of its own each, so a variable
the host spells differently or takes for another setting's shows */
static void compare_launches(const char *base, size_t size)
{
	static const char *const alone[] = { "false", "34", "0.75", "other text" };
	char *folded = NULL, text[64];
	toml_result_t tree;
	int which;

	write_file(base, size);
	config_text_read(base, &tree, &folded, NULL);
	assert(tree.ok);
	for (which = 0; which < NUMBER_OF_CONFIG_SETTINGS; which++)
	{
		const struct config_setting *setting = &config_settings[which];
		const char *texts[] = { setting->environment_style != _environment_value ? "1" :
			alone[setting->type == _config_boolean ? 0 : setting->type == _config_integer ? 1 :
				setting->type == _config_real ? 2 : 3], "0", "" };
		size_t index;

		if (!launch_compared(which))
			continue;
		for (index = 0; index < sizeof(texts) / sizeof(texts[0]); index++)
		{
			assert(setenv(setting->environment, texts[index], 1) == 0);
			compare_launch(which, &tree);
		}
		unsetenv(setting->environment);
	}
	for (which = 0; which < NUMBER_OF_CONFIG_SETTINGS; which++)
	{
		if (!launch_compared(which))
			continue;
		snprintf(text, sizeof(text), "%d", 1000 + which);
		assert(setenv(config_settings[which].environment,
			config_settings[which].type == _config_boolean ? "false" : text, 1) == 0);
	}
	for (which = 0; which < NUMBER_OF_CONFIG_SETTINGS; which++)
		if (launch_compared(which))
			compare_launch(which, &tree);
	toml_free(tree);
	free(folded);
	assert(launched > 3 * (NUMBER_OF_CONFIG_SETTINGS - 80));
}

/* display.mode is a string, display.vsync a boolean, display.render_scale a real, display.screen_width an integer */
static const struct { const char *label, *text; } corpus[] = {
	{ "empty", "" },
	{ "comments", "# one\n[display] # two\nmode = \"a # b\" # three\n#screen_width = 3\nrender_height = 4#5\n" },
	{ "quotes", "[display]\nmode = 'C:\\path \"x\"'\nupscaler = \"it's\"\n" },
	{ "escapes", "[display]\nmode = \"tab\\t quote\\\" slash\\\\ \\u00e9 \\U0001F600 \\x41 \\e\"\n" },
	{ "bad escape", "[display]\nmode = \"\\q\"\nscreen_width = 3\n" },
	{ "multi-line", "[display]\nmode = \"\"\"\nfirst\n  second \\\n   third\"\"\"\nscreen_width = 3\n" },
	{ "multi-line literal", "[display]\nmode = '''\n[audio]\nvolume = 0.5\n'''\nscreen_width = 3\n" },
	{ "dotted keys", "display.screen_width = 640\ndisplay . render_height = 480\n\"display\".'mode' = \"x\"\n" },
	{ "nested table", "[variable.display]\nscreen_width = 9\nlod_scale = 0.5\n[debug]\n" },
	{ "nested table in dotted keys", "variable.display.vsync = false\nvariable.\"display\".mode = '4K'\n" },
	{ "nested table from its parent", "[variable]\ndisplay.screen_width = 9\ndisplay = { vsync = true }\n" },
	{ "nested table inside another", "[variable]\ndisplay = { vsync = true, lod_scale = 2 }\n[display]\nscreen_width = 640\n" },
	{ "inline table", "display = { screen_width = 640, mode = \"x\", vsync = true }\n" },
	{ "repeated table", "[display]\nscreen_width = 1\n[audio]\nvolume = 1\n[display]\nrender_height = 2\n" },
	{ "repeated key", "[display]\nscreen_width = 1\nscreen_width = 2\nmode = \"a\"\nmode = \"b\"\n" },
	{ "repeated key, other type", "[display]\nscreen_width = 1\nscreen_width = \"2\"\n" },
	{ "table over a value", "display = 1\n[display]\nscreen_width = 2\n" },
	{ "array of tables", "[[display]]\nscreen_width = 1\n[[display]]\nscreen_width = 2\n" },
	{ "CRLF", "[display]\r\nscreen_width = 640\r\nmode = \"x\"\r\nvsync = false\r\n" },
	{ "CR alone", "[display]\rwidth = 640\r" },
	{ "byte order mark", "\xef\xbb\xbf[display]\nscreen_width = 640\n" },
	{ "numbers", "[display]\nscreen_width = 0x280\nrender_height = 1_080\nrender_scale = 7e1\nlod_scale = +1\n[audio]\nvolume = -0.0\n" },
	{ "numbers past the end", "[display]\nscreen_width = 99999999999999999999\n" },
	{ "special numbers", "[display]\nrender_scale = inf\nlod_scale = nan\n" },
	{ "leading zero", "[display]\nscreen_width = 0640\n" },
	{ "bare fractions", "[display]\nrender_scale = .5\n" },
	{ "booleans", "[display]\nvsync = true\nfullscreen = false\nallow_portrait = TRUE\n" },
	{ "other types", "[display]\nvsync = 1\nscreen_width = \"640\"\nmode = 3\nrender_scale = true\nrender_height = 1.5\n" },
	{ "dates and arrays", "[display]\nmode = 1979-05-27\nscreen_width = [1, 2]\nrender_height = 3\n" },
	{ "non-ASCII key", "[display]\ngr\xc3\xb6\xc3\x9f" "e = 1\nscreen_width = 640\n" },
	{ "non-ASCII table", "[display]\nscreen_width = 640\n[\xc3\xbc" "ber]\nx = 1\n" },
	{ "bytes that are not text", "[display]\nmode = \"\xff\xfe\"\nscreen_width = 640\n" },
	{ "truncated string", "[display]\nscreen_width = 640\nmode = \"ful" },
	{ "truncated header", "[display]\nscreen_width = 640\n[aud" },
	{ "truncated key", "[display]\nscreen_width = 640\nrender_heig" },
	{ "truncated value", "[display]\nscreen_width = 640\nrender_height =" },
	{ "no last newline", "[display]\nscreen_width = 640" },
	{ "control byte", "[display]\nscreen_width = 640\nmode = \"a\001b\"\n" },
};

/* one line for each setting, in tables that repeat as the list's order has them */
static char *every_setting(size_t *size)
{
	size_t capacity = (size_t)NUMBER_OF_CONFIG_SETTINGS * 256;
	char *text = calloc(1, capacity), table[128] = "";
	int index;

	assert(text);
	*size = 0;
	for (index = 0; index < NUMBER_OF_CONFIG_SETTINGS; index++)
	{
		static const char *const samples[] = { "true", "12", "0.25", "\"some text\"" };
		const struct config_setting *setting = &config_settings[index];
		const char *key = strrchr(setting->name, '.');
		int sample = setting->type == _config_boolean ? 0 : setting->type == _config_integer ? 1 :
			setting->type == _config_real ? 2 : 3;
		int length = key ? (int)(key - setting->name) : 0;

		/* a graphics mode sets other settings for the host before the game has applied it (host_graphics_mode_value) */
		if (!key || !strcmp(setting->name, "display.graphics"))
			continue;
		if ((int)strlen(table) != length || strncmp(table, setting->name, (size_t)length))
		{
			snprintf(table, sizeof(table), "%.*s", length, setting->name);
			*size += (size_t)snprintf(text + *size, capacity - *size, "[%s]\n", table);
		}
		*size += (size_t)snprintf(text + *size, capacity - *size, "%s = %s\n", key + 1, samples[sample]);
		assert(*size < capacity);
	}
	return text;
}

static unsigned long long random_state;

static size_t random_below(size_t limit)
{
	random_state = random_state * 6364136223846793005ULL + 1442695040888963407ULL;
	return (size_t)(random_state >> 33) % limit;
}

/* a run of the file's lines with one or three tokens put in, and sometimes a few bytes taken out */
static void random_edit(const char *base, size_t base_size, unsigned long seed)
{
	static const char *const tokens[] = { "\"", "'", "\\", "\n", "\r", "\r\n", "[", "]", "[[", "]]", "=", ".", ",", "{",
		"}", "#", " ", "\t", "\001", "\177", "\xc3\xa9", "\xff", "\xef\xbb\xbf", "\"\"\"", "'''", "0x", "_", "-", "+",
		"e", "1", "true", "inf", "nan", "\\u00e9", "\\x41", "1979-05-27", "\n[a]\n", "\n[display]\n", "\nmode = 1\n" };
	char text[4096], label[64];
	size_t from, size, edits;

	random_state = seed * 7919ULL + 154;
	random_below(2);
	from = random_below(base_size);
	while (from && base[from - 1] != '\n')
		from--;
	size = 200 + random_below(2000);
	if (size > base_size - from)
		size = base_size - from;
	/* whole lines, so that what breaks the file is the edit */
	while (size && base[from + size - 1] != '\n')
		size--;
	memcpy(text, base + from, size);
	for (edits = random_below(3) ? 1 : 3; edits; edits--)
	{
		const char *token = tokens[random_below(sizeof(tokens) / sizeof(tokens[0]))];
		size_t at = random_below(size + 1), cut = random_below(3) ? 0 : random_below(4), length = strlen(token);

		if (cut > size - at)
			cut = size - at;
		memmove(text + at + length, text + at + cut, size - at - cut);
		memcpy(text + at, token, length);
		size += length - cut;
	}
	snprintf(label, sizeof(label), "random edit %lu", seed);
	compare(label, text, size);
	if (disagreements && disagreements <= 10)
		fprintf(stderr, "---\n%.*s\n---\n", (int)size, text);
}

int main(void)
{
	static const char with_nul[] = "[display]\nscreen_width = 640\n\0height = 480\n";
	char folder[256], *base, *large;
	size_t index, size, large_size = 1 << 20;
	long before;

	/* a variable wins over the file for the host */
	for (index = 0; index < (size_t)NUMBER_OF_CONFIG_SETTINGS; index++)
		if (config_settings[index].environment)
			unsetenv(config_settings[index].environment);
	assert(test_mkdtemp(folder, sizeof(folder), "config-readers") && chdir(folder) == 0);

	for (index = 0; index < sizeof(corpus) / sizeof(corpus[0]); index++)
		compare(corpus[index].label, corpus[index].text, strlen(corpus[index].text));
	printf("config readers: %ld odd files, %ld parse, %ld values\n", files, parsed, values);
	assert(parsed > 15 && parsed < files && values > 30);
	compare("a zero byte", with_nul, sizeof(with_nul) - 1);

	/* every setting has its own type's value in both */
	base = every_setting(&size);
	before = values;
	compare("every setting", base, size);
	assert(values - before >= NUMBER_OF_CONFIG_SETTINGS - 2);

	/* the same past a megabyte of comments */
	large = malloc(large_size + size);
	assert(large);
	for (index = 0; index < large_size; index++)
		large[index] = index % 64 == 63 ? '\n' : '#';
	memcpy(large + large_size, base, size);
	before = values;
	compare("a very large file", large, large_size + size);
	assert(values - before >= NUMBER_OF_CONFIG_SETTINGS - 2);

	before = parsed;
	for (index = 0; index < FUZZ_FILES; index++)
		random_edit(base, size, (unsigned long)index);
	printf("config readers: %ld of %d random edits parse\n", parsed - before, FUZZ_FILES);
	assert(parsed - before > FUZZ_FILES / 8 && parsed - before < FUZZ_FILES);

	compare_launches(base, size);

	free(large);
	free(base);
	printf("config readers: %ld files (%ld parse), %ld values, %ld of another type, %ld from the environment, %ld disagreements\n",
		files, parsed, values, other_types, launched, disagreements);
	return disagreements != 0;
}
