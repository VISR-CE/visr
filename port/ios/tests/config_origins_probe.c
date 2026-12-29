/* The settings' layers (port/linux/src/port_config.c): the built-in default, the device's profile over it
(HALO_DEVICE_PROFILE_VALUES, as the iOS host passes it), a value somebody chose in config.toml over that, and the
environment over all; config.origins, which tells a chosen value from a default the game wrote; and a scene
class's values. Each case is a sequence of launches over one data folder, as a device sees them. Built by
tools/ios_test.py with HALO_ILP32, the Apple builds' settings. */
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* platform.h reads the Xbox SDK's headers; port_config.c needs only its log */
#define __HALO_LINUX_PLATFORM_H
void platform_log(const char *format, ...) __attribute__((format(printf, 1, 2)));

static char logged[1 << 18];

/* fake: captures log lines the probe reads back */
void platform_log(const char *format, ...)
{
	size_t length = strlen(logged);
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(logged + length, sizeof(logged) - length, format, arguments);
	va_end(arguments);
	length = strlen(logged);
	if (length + 1 < sizeof(logged))
		strcat(logged, "\n");
}

static int external_active;
int host_external_active(void) { return external_active; }

int host_device_profile_pending(char *values, unsigned long capacity, char *version, unsigned long size) { (void)values; (void)capacity; (void)version; (void)size; return 0; }
void host_device_profile_applied(int point, int networked, int changed, int metalfx, int frame_rate) { (void)point; (void)networked; (void)changed; (void)metalfx; (void)frame_rate; }
#include "config_save_fake.h"
#include "port_config.c"
#include "tomlc17.c"
#include "test_tmpdir.h"

static char directory[PATH_MAX], path[PATH_MAX + 32], origins[PATH_MAX + 32];

static void write_text(const char *file, const char *text)
{
	FILE *out = fopen(file, "wb");

	assert(out);
	fputs(text, out);
	fclose(out);
}

static char *read_text(const char *file)
{
	size_t size = 0;
	char *text = config_read_file(file, &size);

	return text ? text : strdup("");
}

static int file_has(const char *file, const char *needle)
{
	char *text = read_text(file);
	int found = strstr(text, needle) != NULL;

	free(text);
	return found;
}

static int count(const char *text, const char *needle)
{
	int found = 0;

	for (text = strstr(text, needle); text; text = strstr(text + 1, needle))
		found++;
	return found;
}

/* the next launch: everything the game keeps in memory forgotten, with this profile from the host ("" for none) */
static void launch(const char *profile)
{
	size_t index;

	for (index = 0; index < NUMBER_OF_CONFIG_SETTINGS; index++)
	{
		struct config_setting_state *state = &config_states[index];
		int layer;

		for (layer = 0; layer < state->profile_count; layer++)
		{
			free(state->profile[layer].text);
			free(state->profile[layer].source);
		}
		for (layer = 0; layer < NUMBER_OF_CONFIG_SCENES; layer++)
		{
			free(state->scene[layer].text);
			free(state->scene[layer].source);
			free(state->scene_value[layer].string);
			free(state->external[layer].text);
			free(state->external[layer].source);
			free(state->external_value[layer].string);
		}
		free(state->variable.text);
		free(state->variable.source);
		free(state->variable_value.string);
		free(state->device.string);
		free(state->device_literal);
		free(state->origin_literal);
		memset(state, 0, sizeof(*state));
	}
	if (*profile)
		setenv("HALO_DEVICE_PROFILE_VALUES", profile, 1);
	else
		unsetenv("HALO_DEVICE_PROFILE_VALUES");
	config_loaded = 0;
	config_workload_is_variable = 0;
	config_workload_hold_30 = 0;
	config_graphics_stored = GRAPHICS_MODE_ENHANCED;
	config_graphics_head = 0;
	logged[0] = 0;
	/* (any question loads) */
	(void)config_boolean("display.vsync");
}

static void fresh(void)
{
	unlink(path);
	unlink(origins);
}

#define TV_CLASS "display.renderer\tmetal\tclass Apple TV\n" "display.render_height\t1080\tclass Apple TV\n" \
	"display.upscaled_textures\tfalse\tclass Apple TV\n"
#define TV_MODEL TV_CLASS "display.render_scale\t0.5\tmodel Apple TV HD\n" \
	"display.render_scale\t0.667\tmodel Apple TV HD\tmenu\n" "display.render_scale\t0.5\tmodel Apple TV HD\tcutscene\n"

/* the layers on a first launch, and what the file and the log then hold */
static void check_first_launch(void)
{
	char *text;

	fresh();
	launch(TV_MODEL);
	assert(!strcmp(config_string("display.renderer"), "metal") && config_integer("display.render_height") == 1080);
	assert(!config_boolean("display.upscaled_textures") && config_real("display.render_scale") == 0.5);
	/* (a setting no profile names: its default) */
	assert(config_integer("display.shadow_map_size") == 128 && config_real("display.render_quality") == 0.6);
	/* the file is written with the values in force, every line live as it always was */
	assert(file_has(path, "\nrenderer = \"metal\"\n") && file_has(path, "\nrender_height = 1080\n"));
	assert(file_has(path, "\nupscaled_textures = false\n") && file_has(path, "\nrender_scale = 0.5\n"));
	/* (display.render_quality is Apple Vision Pro's alone: read here, but not written into this device's file) */
	assert(file_has(path, "\nshadow_map_size = 128\n") && !file_has(path, "render_quality"));
	/* and each recorded as a default the game wrote */
	assert(file_has(origins, "display.render_height\tdefault\t1080\n") && file_has(origins, "display.renderer\tdefault\t\"metal\"\n"));
	assert(file_has(origins, "display.shadow_map_size\tdefault\t128\n") && !file_has(origins, "\tchosen"));
	/* the log names the layer of each value a profile set, and only settings a profile may set */
	assert(strstr(logged, "settings: display.render_height = 1080 [class Apple TV] over 0 [default]"));
	assert(strstr(logged, "settings: display.render_scale = 0.5 [model Apple TV HD] over 1.0 [default]; menu 0.667 "
		"[model Apple TV HD]; cutscene 0.5 [model Apple TV HD]"));
	assert(strstr(logged, "settings: display.renderer = \"metal\" [class Apple TV] over \"metal\" [default]"));
	assert(!strstr(logged, "settings: display.shadow_map_size") && !strstr(logged, "settings: network.") &&
		!strstr(logged, "settings: paths."));
	/* Defaults in the menus shows the device's value */
	{
		char shown[64];

		assert(config_default("display.render_height", shown, sizeof(shown)) && !strcmp(shown, "1080"));
		assert(config_default("display.renderer", shown, sizeof(shown)) && !strcmp(shown, "metal"));
		assert(config_default("display.shadow_map_size", shown, sizeof(shown)) && !strcmp(shown, "128"));
	}

	/* the same launch again changes nothing on disk and says nothing new */
	text = read_text(path);
	launch(TV_MODEL);
	assert(file_has(path, text) && !strstr(logged, "it is now") && !strstr(logged, "added"));
	assert(config_integer("display.render_height") == 1080);
	free(text);

	/* a model's value over its class's, and the layers in the log */
	launch(TV_CLASS "display.render_height\t720\tmodel Small\n");
	assert(config_integer("display.render_height") == 720);
	assert(strstr(logged, "settings: display.render_height = 720 [model Small] over 1080 [class Apple TV] over 0 [default]"));
}

/* a profile that changes (an app update, a drop-in file arriving and leaving) reaches a setting nobody chose,
and never one somebody did */
static void check_profile_changes(void)
{
	fresh();
	launch(TV_MODEL);
	/* the player turns upscaled textures on with the Settings app's switch: the host writes the line */
	{
		char *text = read_text(path), *changed = config_text_set(text, "display.upscaled_textures", "true");

		write_text(path, changed);
		free(text);
		free(changed);
	}
	/* the level load's reread sees it at once */
	assert(config_reload_boolean("display.upscaled_textures"));
	launch(TV_MODEL);
	assert(config_boolean("display.upscaled_textures"));
	assert(file_has(origins, "display.upscaled_textures\tchosen\n"));
	assert(strstr(logged, "settings: display.upscaled_textures = true [config.toml, chosen] over false [class Apple TV] "
		"over true [default]"));

	/* a drop-in file arrives: 900 lines, upscaled textures off again, a new shadow size */
	launch(TV_MODEL "display.render_height\t900\tDROP-IN FILE\n" "display.upscaled_textures\tfalse\tDROP-IN FILE\n"
		"display.shadow_map_size\t256\tDROP-IN FILE\n");
	assert(config_integer("display.render_height") == 900 && config_integer("display.shadow_map_size") == 256);
	assert(strstr(logged, "settings: display.render_height was the default 1080 in config.toml; it is now this device's 900"));
	assert(file_has(path, "\nrender_height = 900\n") && file_has(path, "\nshadow_map_size = 256\n"));
	assert(strstr(logged, "settings: display.render_height = 900 [DROP-IN FILE] over 1080 [class Apple TV] over 0 [default]"));
	/* (the player's choice stands, in the game and in the file) */
	assert(config_boolean("display.upscaled_textures") && file_has(path, "\nupscaled_textures = true\n"));
	assert(config_reload_boolean("display.upscaled_textures"));

	/* the drop-in file is deleted: the app's own values come back */
	launch(TV_MODEL);
	assert(config_integer("display.render_height") == 1080 && config_integer("display.shadow_map_size") == 128);
	assert(file_has(path, "\nrender_height = 1080\n") && file_has(path, "\nshadow_map_size = 128\n"));
	assert(config_boolean("display.upscaled_textures"));

	/* debug.device_profile = "none" (the host passes no values): the built-in defaults, the choice still kept */
	launch("");
	assert(config_integer("display.render_height") == 0 && !strcmp(config_string("display.renderer"), "metal"));
	assert(config_real("display.render_scale") == 1.0 && config_boolean("display.upscaled_textures"));
	assert(file_has(path, "\nrender_height = 0\n") && file_has(path, "\nrenderer = \"metal\"\n"));
	launch(TV_MODEL);
	assert(config_integer("display.render_height") == 1080 && !strcmp(config_string("display.renderer"), "metal"));
}

/* the level-load reread of a setting the profile turns off and nobody chose (the Apple TV's upscaled textures) */
static void check_reload(void)
{
	fresh();
	launch(TV_MODEL);
	assert(!config_boolean("display.upscaled_textures"));
	assert(!config_reload_boolean("display.upscaled_textures"));
	/* and with the file gone under the running game (tvOS empties Caches): still the device's value */
	unlink(path);
	assert(!config_reload_boolean("display.upscaled_textures"));
	/* the environment still wins */
	setenv("HALO_UPSCALED_TEXTURES", "true", 1);
	assert(config_reload_boolean("display.upscaled_textures"));
	unsetenv("HALO_UPSCALED_TEXTURES");
}

/* an install from before profiles: every setting live at whatever its build's default was, and no config.origins */
static void check_old_install(void)
{
	fresh();
	write_text(path,
		"[display]\n"
		"# a comment of mine\n"
		"render_height = 0\n"            /* the default: written, not chosen */
		"frame_pacing = \"tick\"\n"      /* a default main once shipped */
		"foveation = false\n"            /* another */
		"anisotropic_filtering = 4\n"    /* never a default: chosen */
		"shadow_map_size = 128\n"
		"render_scale = 1.0\n"
		"renderer = \"metal\"\n"         /* the default and what the profile says: follows it from now on */
		"upscaled_textures = true\n"
		"\n[input]\n"
		"turn = \"smooth\"\n"            /* once the default, but a player's setting: kept */
		"\n[network]\n"
		"online = true\n");              /* likewise */
	launch(TV_MODEL);
	assert(config_integer("display.render_height") == 1080 && !strcmp(config_string("display.frame_pacing"), "off"));
	assert(config_boolean("display.foveation") && config_integer("display.anisotropic_filtering") == 4);
	assert(config_real("display.render_scale") == 0.5 && !config_boolean("display.upscaled_textures"));
	assert(!strcmp(config_string("input.turn"), "smooth") && config_boolean("network.online"));
	/* said once, with what to do about it */
	assert(strstr(logged, "settings: display.frame_pacing = \"tick\" in config.toml is a default an earlier version wrote, "
		"not a choice: it becomes this device's \"off\". If you chose \"tick\", set it again and it stays"));
	assert(strstr(logged, "settings: display.render_height = 0 in config.toml is a default an earlier version wrote"));
	assert(strstr(logged, "settings: display.upscaled_textures = true in config.toml is a default"));
	assert(!strstr(logged, "input.turn = ") && !strstr(logged, "network.online = "));
	/* (display.foveation, Apple Vision Pro's alone, was a default the game wrote: it leaves this device's file;
	input.turn, Apple Vision Pro's alone but chosen, stays and is named in the log) */
	assert(file_has(path, "# a comment of mine\nrender_height = 1080\nframe_pacing = \"off\"\n"
		"anisotropic_filtering = 4\n"));
	assert(strstr(logged, "settings: input.turn in config.toml is not a setting of this device; it is in force as set"));
	assert(file_has(origins, "display.anisotropic_filtering\tchosen\n") && file_has(origins, "input.turn\tchosen\n"));
	assert(file_has(origins, "display.renderer\tdefault\t\"metal\"\n"));
	launch(TV_MODEL);
	assert(!strstr(logged, "an earlier version wrote") && !strstr(logged, "it is now"));

	/* the player who did want "tick" sets it again, by hand or in a menu: it stays */
	{
		char *text = read_text(path), *changed = config_text_set(text, "display.frame_pacing", "\"tick\"");

		write_text(path, changed);
		free(text);
		free(changed);
	}
	launch(TV_MODEL);
	assert(!strcmp(config_string("display.frame_pacing"), "tick") && file_has(origins, "display.frame_pacing\tchosen\n"));
	launch(TV_MODEL);
	assert(!strcmp(config_string("display.frame_pacing"), "tick") && file_has(path, "\nframe_pacing = \"tick\"\n"));
}

/* tools: a run's --set written into the file (mac_run.merge_config), a key a session removes
(device-run.py remove_keys), a runner's whole file with every value marked chosen (mac_run.py prepare), and
config.origins lost */
static void check_tools(void)
{
	char *text, *changed;
	size_t before;

	fresh();
	launch(TV_MODEL);
	/* --set display.render_scale=1.0 and --set display.upscaled_textures=true: both in force */
	text = read_text(path);
	changed = config_text_set(text, "display.render_scale", "1.0");
	free(text);
	text = config_text_set(changed, "display.upscaled_textures", "true");
	write_text(path, text);
	free(changed);
	free(text);
	launch(TV_MODEL);
	assert(config_real("display.render_scale") == 1.0 && config_boolean("display.upscaled_textures"));
	/* (a chosen render scale is the render scale in every scene) */
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 1.0);
	assert(strstr(logged, "menu 0.667 [model Apple TV HD] (not used: the value is set)"));

	/* the next run does not set them, and removes their lines with their comments: the device's values again,
	and the file no longer than it was */
	text = read_text(path);
	before = strlen(text);
	{
		struct config_text out = { NULL, 0, 0 };
		const char *line;

		for (line = text; *line;)
		{
			const char *end = line + strcspn(line, "\n");
			const char *next = *end ? end + 1 : end;
			char *copy = config_copy(line, (size_t)(next - line));

			if (strncmp(line, "render_scale =", 14) && strncmp(line, "upscaled_textures =", 19))
				config_append(&out, copy);
			free(copy);
			line = next;
		}
		write_text(path, out.buffer);
		free(out.buffer);
	}
	free(text);
	launch(TV_MODEL);
	assert(config_real("display.render_scale") == 0.5 && !config_boolean("display.upscaled_textures"));
	assert(file_has(path, "\nrender_scale = 0.5\n") && file_has(origins, "display.render_scale\tdefault\t0.5\n"));
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 0.667);
	text = read_text(path);
	assert(count(text, "\nrender_scale =") == 1 && count(text, "\nupscaled_textures =") == 1);
	free(text);
	(void)before;

	/* a runner's file: every value marked chosen, the ones equal to a default included, so no profile moves one */
	fresh();
	write_text(path, "[display]\nrender_height = 0\nrenderer = \"gl\"\nshadow_map_size = 128\nupscaled_textures = true\n"
		"render_scale = 1.0\n");
	write_text(origins, "display.render_height\tchosen\ndisplay.renderer\tchosen\ndisplay.shadow_map_size\tchosen\n"
		"display.upscaled_textures\tchosen\ndisplay.render_scale\tchosen\n");
	launch(TV_MODEL "display.shadow_map_size\t256\tmodel Apple TV HD\n");
	assert(config_integer("display.render_height") == 0 && !strcmp(config_string("display.renderer"), "gl"));
	assert(config_integer("display.shadow_map_size") == 128 && config_boolean("display.upscaled_textures"));
	assert(config_real("display.render_scale") == 1.0 && config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 1.0);
	assert(file_has(path, "render_height = 0\nrenderer = \"gl\"\nshadow_map_size = 128\nupscaled_textures = true\n"));
	assert(!strstr(logged, "it is now") && !strstr(logged, "an earlier version wrote"));

	/* config.origins lost (tvOS emptied part of Caches): values the profile wrote are still this device's, so
	they go on following it; a chosen one that is no default stays chosen */
	fresh();
	launch(TV_MODEL);
	text = read_text(path);
	changed = config_text_set(text, "display.anisotropic_filtering", "2");
	write_text(path, changed);
	free(text);
	free(changed);
	launch(TV_MODEL);
	unlink(origins);
	launch(TV_CLASS "display.render_height\t720\tmodel Apple TV HD\n");
	assert(config_integer("display.anisotropic_filtering") == 2 && file_has(origins, "display.anisotropic_filtering\tchosen\n"));
	assert(!strcmp(config_string("display.renderer"), "metal") && file_has(origins, "display.renderer\tdefault\t\"metal\"\n"));
	/* (1080 was the old profile's value and is not this one's: with the record lost it reads as a choice. The
	log shows it as config.toml's, and Defaults in the menus hands it back) */
	assert(config_integer("display.render_height") == 1080 && file_has(origins, "display.render_height\tchosen\n"));
	assert(strstr(logged, "settings: display.render_height = 1080 [config.toml, chosen] over 720 [model Apple TV HD]"));
}

/* the menus: a row changed and saved is the player's; Defaults then OK gives it back to the profile */
static void check_menus(void)
{
	char shown[64];

	fresh();
	launch(TV_MODEL);
	assert(config_write("display.shadow_map_size", "1024"));
	assert(config_integer("display.shadow_map_size") == 1024 && file_has(origins, "display.shadow_map_size\tchosen\n"));
	assert(config_write_boolean("display.upscaled_textures", 1) && file_has(origins, "display.upscaled_textures\tchosen\n"));
	launch(TV_MODEL "display.shadow_map_size\t256\tmodel Apple TV HD\n");
	assert(config_integer("display.shadow_map_size") == 1024 && config_boolean("display.upscaled_textures"));
	/* Defaults shows the device's values, and OK writes them */
	assert(config_default("display.shadow_map_size", shown, sizeof(shown)) && !strcmp(shown, "256"));
	assert(config_write("display.shadow_map_size", shown));
	assert(config_default("display.upscaled_textures", shown, sizeof(shown)) && !strcmp(shown, "false"));
	assert(config_write("display.upscaled_textures", shown));
	assert(file_has(origins, "display.shadow_map_size\tdefault\t256\n") && !file_has(origins, "display.upscaled_textures\tchosen"));
	/* so a later profile reaches them again */
	launch(TV_MODEL "display.shadow_map_size\t512\tmodel Apple TV HD\n");
	assert(config_integer("display.shadow_map_size") == 512 && !config_boolean("display.upscaled_textures"));
	/* the menus ask whether a profile sets a setting (its campaign value, config_default, is then the device's) */
	assert(config_profile_sets("display.shadow_map_size") && config_profile_sets("display.render_scale"));
	assert(!config_profile_sets("audio.volume") && !config_profile_sets("no.such.setting"));
	/* a setting no profile names behaves the same against its built-in default */
	assert(config_write("audio.volume", "0.5"));
	assert(config_explicit("audio.volume"));
	assert(file_has(origins, "audio.volume\tchosen\n"));
	assert(config_write("audio.volume", "1.0"));
	assert(file_has(origins, "audio.volume\tdefault\t1.0\n"));
	assert(!config_explicit("audio.volume"));
	/* a tuning value written from a menu or a debug chord is in force for this run and never reaches the files */
	{
		char *before = read_text(path), *before_origins = read_text(origins);

		assert(config_write("input.aim_steady", "1.5") && config_real("input.aim_steady") == 1.5);
		assert(file_has(path, before) && file_has(origins, before_origins) && !file_has(path, "\naim_steady = "));
		assert(strstr(logged, "settings: input.aim_steady is a tuning value: 1.5 for this run only, not written to config.toml"));
		free(before);
		free(before_origins);
	}
}

/* the environment over everything, and what a profile may not do */
static void check_environment_and_refusals(void)
{
	fresh();
	setenv("HALO_RENDER_HEIGHT", "480", 1);
	launch(TV_MODEL);
	assert(config_integer("display.render_height") == 480);
	assert(config_explicit("display.render_height"));
	assert(strstr(logged, "settings: display.render_height = 480 [environment HALO_RENDER_HEIGHT] over 1080 [class Apple TV] "
		"over 0 [default]"));
	/* (the file keeps the device's value: the environment is one run's) */
	assert(file_has(path, "\nrender_height = 1080\n"));
	unsetenv("HALO_RENDER_HEIGHT");
	/* an environment render scale is the scale in every scene */
	setenv("HALO_RENDER_SCALE", "0.75", 1);
	launch(TV_MODEL);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 0.75);
	unsetenv("HALO_RENDER_SCALE");

	/* settings that are the player's, a setting that does not exist, a scene class this build has not, and a
	setting that cannot change by scene: each ignored and named */
	fresh();
	launch("network.coop_public\ttrue\tmodel Bad\n" "input.turn\tsmooth\tmodel Bad\n" "paths.data\t/tmp\tmodel Bad\n"
		"debug.exit_after\t1.0\tmodel Bad\n" "display.nonsense\t1\tmodel Bad\n" "display.stereo\thead\tmodel Bad\n"
		"display.render_scale\t0.5\tmodel Bad\tloading\n" "display.shadow_map_size\t128\tmodel Bad\tmenu\n"
		"display.shadow_map_size\t256\tmodel Bad\n" "broken line\n\n");
	assert(!config_boolean("network.coop_public") && !strcmp(config_string("input.turn"), "snap"));
	assert(config_real("debug.exit_after") == 0.0);
	assert(!strcmp(config_string("display.stereo"), "off") && config_integer("display.shadow_map_size") == 256);
	assert(strstr(logged, "the device profile sets network.coop_public, which is not a setting a profile may set"));
	assert(strstr(logged, "the device profile sets paths.data,") && strstr(logged, "the device profile sets display.stereo,"));
	assert(strstr(logged, "sets display.render_scale for scene class loading") &&
		strstr(logged, "sets display.shadow_map_size for scene class menu"));
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 1.0);
}

/* scene classes: the profile's value for the class, the gameplay value elsewhere */
static void check_scenes(void)
{
	char text[256];

	fresh();
	launch(TV_MODEL);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 0.5);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 0.667);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_CUTSCENE) == 0.5);
	assert(config_scene_real("display.render_scale", 99) == 0.5 && config_scene_real("display.render_scale", -1) == 0.5);
	/* (a setting with no scene value) */
	assert(config_scene_real("display.render_quality", CONFIG_SCENE_MENU) == 0.6);
	assert(config_scene_describe(CONFIG_SCENE_MENU, text, sizeof(text)) &&
		!strcmp(text, "display.render_scale 0.667 [model Apple TV HD]"));
	assert(!config_scene_describe(CONFIG_SCENE_GAMEPLAY, text, sizeof(text)));
	assert(!strcmp(config_scene_name(CONFIG_SCENE_CUTSCENE), "cutscene"));
	/* a render height for a scene class (an integer setting) */
	launch(TV_CLASS "display.render_height\t720\tmodel 4K\n" "display.render_height\t1080\tmodel 4K\tmenu\n");
	assert(config_scene_integer("display.render_height", CONFIG_SCENE_GAMEPLAY) == 720);
	assert(config_scene_integer("display.render_height", CONFIG_SCENE_MENU) == 1080);
	assert(config_scene_integer("display.render_height", CONFIG_SCENE_CUTSCENE) == 720);
	assert(strstr(logged, "settings: display.render_height = 720 [model 4K] over 1080 [class Apple TV] over 0 [default]; "
		"menu 1080 [model 4K]"));
	launch(TV_MODEL);
	/* a drop-in file's scene value over the model's */
	launch(TV_MODEL "display.render_scale\t1\tDROP-IN FILE\tmenu\n");
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 1.0);
	/* a scene class's frame rate: the class's own value only, since the setting itself is the Mac app's cap */
	launch(TV_MODEL "display.frame_rate\t30\tmodel Apple TV HD\tcutscene\n");
	assert(config_scene_string("display.frame_rate", CONFIG_SCENE_CUTSCENE, text, sizeof(text)) && !strcmp(text, "30"));
	assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_MENU, text, sizeof(text)) && !strcmp(text, "display"));
	assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)));
	assert(config_scene_describe(CONFIG_SCENE_CUTSCENE, text, sizeof(text)) &&
		!strcmp(text, "display.render_scale 0.5 [model Apple TV HD], display.frame_rate \"30\" [model Apple TV HD]"));
	/* (one the player set is the rate everywhere: no class's value applies) */
	assert(config_write("display.frame_rate", "120"));
	assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_CUTSCENE, text, sizeof(text)) && !strcmp(text, "120"));
	/* no profile: no scene values */
	launch("");
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 1.0);
	assert(!config_scene_describe(CONFIG_SCENE_MENU, text, sizeof(text)));
}

/* a built-in default that changes between builds reaches an install that never chose the setting (the bug of
2026-10-13), with no profile at all */
static void check_changed_default(void)
{
	fresh();
	launch("");
	assert(file_has(path, "\nvolume = 1.0\n") && file_has(origins, "audio.volume\tdefault\t1.0\n"));
	/* as an earlier build with another default left it */
	{
		char *text = read_text(path), *changed = config_text_set(text, "audio.volume", "0.5");
		char *record = read_text(origins), *line = strstr(record, "audio.volume\tdefault\t1.0");

		write_text(path, changed);
		assert(line);
		memcpy(line + strlen("audio.volume\tdefault\t"), "0.5", 3);
		write_text(origins, record);
		free(text);
		free(changed);
		free(record);
	}
	launch("");
	assert(config_real("audio.volume") == 1.0 && file_has(path, "\nvolume = 1.0\n"));
	assert(strstr(logged, "settings: audio.volume was the default 0.5 in config.toml; it is now this device's 1.0"));
}

/* setting tiers (port_config.c's enum config_tier): a tuning value and another device's setting are never written,
   a line the game wrote for one as a default leaves the file with its comment, one somebody chose stays in force,
   and Apple Vision Pro's own settings are written only on Apple Vision Pro */
static void check_tiers(void)
{
	char *text;

	/* a stored tier exactly where it is not derived: a missing tier would fail open (written as a player's) */
	{
		size_t index;

		for (index = 0; index < NUMBER_OF_CONFIG_SETTINGS; index++)
		{
			int derived = !strncmp(config_settings[index].name, "debug.", 6) || config_is_profile_setting(index);

			if (derived != (config_settings[index].tier == _tier_derived))
			{
				fprintf(stderr, "config_origins_probe: %s's tier\n", config_settings[index].name);
				assert(0);
			}
		}
	}

	/* an iPhone, iPad or Apple TV: no headset setting and no tuning value in the file, though both read */
	fresh();
	setenv("HALO_HOST_VISIONOS", "0", 1);
	launch("");
	assert(!file_has(path, "\naim = ") && !file_has(path, "\nstereo = ") && !file_has(path, "\naim_loss_grace = 0.5"));
	assert(!file_has(path, "\naim_steady = ") && !file_has(path, "\naim_pitch_offset = ") && !file_has(path, "\nhud_distance = "));
	assert(!file_has(origins, "input.aim\t") && !file_has(origins, "input.aim_steady\t"));
	assert(!strcmp(config_string("input.aim"), "auto") && config_real("input.aim_steady_zoom_8x") == 2.0);
	assert(file_has(path, "\nvolume = 1.0\n"));

	/* Apple Vision Pro: its player and profile settings, still no tuning value */
	fresh();
	setenv("HALO_HOST_VISIONOS", "1", 1);
	launch("");
	assert(file_has(path, "\naim = \"auto\"\n") && file_has(path, "\naim_hand = \"right\"\n"));
	assert(file_has(path, "\nstereo = ") && file_has(path, "\naim_loss_grace = ") && file_has(path, "\nfoveation = "));
	assert(!file_has(path, "\naim_steady = ") && !file_has(path, "\naim_pitch_offset = ") && !file_has(path, "\nhud_distance = "));
	assert(!file_has(path, "\naim_origin_raise = ") && !file_has(path, "\nreticle_ease = "));
	/* (the turn and vehicle-screen choices stay the player's until the COMFORT row replaces them) */
	assert(file_has(path, "\nturn = \"snap\"\n") && file_has(path, "\nsnap_angle = "));

	/* a headset file an earlier version wrote: its tuning defaults go with their comments, a chosen one stays */
	fresh();
	write_text(path,
		"[display]\n"
		"stereo = \"head\"\n"
		"\n"
		"# With display.stereo = \"head\": how far ahead the HUD sits.\n"
		"# In meters.\n"
		"hud_distance = 2.0\n"
		"\n"
		"# a comment of mine\n"
		"\n"
		"# The HUD's size.\n"
		"hud_scale = 1.0\n"
		"\n[input]\n"
		"\n"
		"# How much a hand's tremor is smoothed.\n"
		"aim_steady = 0.0\n"
		"\n"
		"# The aim ray's start.\n"
		"aim_origin_raise = 0.3\n"
		"aim_hand = \"left\"\n");
	write_text(origins, "display.stereo\tchosen\ndisplay.hud_distance\tdefault\t2.0\ndisplay.hud_scale\tdefault\t1.0\n"
		"input.aim_steady\tdefault\t0.0\ninput.aim_origin_raise\tchosen\ninput.aim_hand\tchosen\n");
	launch("");
	text = read_text(path);
	assert(!strstr(text, "\nhud_distance = ") && !strstr(text, "how far ahead the HUD sits") && !strstr(text, "# In meters.\n"));
	assert(!strstr(text, "\nhud_scale = ") && !strstr(text, "# The HUD's size.\n") && strstr(text, "\n# a comment of mine\n"));
	assert(!strstr(text, "\naim_steady = ") && !strstr(text, "# How much a hand's tremor is smoothed.\n"));
	assert(strstr(text, "# The aim ray's start.\naim_origin_raise = 0.3\naim_hand = \"left\"\n"));
	assert(strstr(text, "[display]\nstereo = \"head\"\n"));
	free(text);
	assert(config_real("input.aim_origin_raise") == 0.3 && config_real("display.hud_distance") == 2.0);
	assert(!file_has(origins, "display.hud_distance") && !file_has(origins, "input.aim_steady\t"));
	assert(file_has(origins, "input.aim_origin_raise\tchosen\n"));
	assert(strstr(logged, "settings: input.aim_origin_raise in config.toml is a tuning value, not a player setting; "
		"it is in force as set"));
	/* the next launch changes nothing more */
	text = read_text(path);
	launch("");
	assert(file_has(path, text));
	free(text);

	/* every tuning value a debug chord or a menu might write stays out of both files */
	{
		char *before = read_text(path), *before_origins = read_text(origins);
		size_t index;
		int tuning = 0;

		for (index = 0; index < NUMBER_OF_CONFIG_SETTINGS; index++)
		{
			char value[600];

			if (config_settings[index].tier != _tier_tuning)
				continue;
			tuning++;
			assert(config_default(config_settings[index].name, value, sizeof(value)));
			assert(config_write(config_settings[index].name, value));
		}
		assert(tuning > 50 && file_has(path, before) && file_has(origins, before_origins));
		free(before);
		free(before_origins);
	}

	/* a file whose top-level dotted key (input.hud_scale_unused) makes the table `input`: the input settings added to it
	   are dotted keys next to it, never a header that would open the table again, so the completed file parses; a
	   written default of a setting this device does not write (display.hud_scale) is forgotten as in any other file;
	   and the next launch has nothing to change */
	fresh();
	write_text(path, "input.hud_scale_unused = 1\ndisplay.hud_scale = 1.0\n");
	write_text(origins, "display.hud_scale\tdefault\t1.0\n");
	launch("");
	text = read_text(path);
	assert(config_text_parse(text, NULL) && !strstr(text, "\n[input]"));
	assert(strstr(text, "input.hud_scale_unused = 1\n") && strstr(text, "display.graphics = "));
	assert(!strstr(logged, "not writing"));
	launch("");
	assert(file_has(path, text));
	free(text);

	/* an edit of the file that is refused (display is an inline table: no key can be added to it from outside) leaves
	   config.origins as it was, whole: the setting stays the profile's on every launch, where recording the default
	   that was never written would turn the file's old value into the player's choice at the second launch */
	{
		int round;

		fresh();
		write_text(path, "display = { render_scale = 1.0 }\n");
		for (round = 0; round < 3; round++)
		{
			char *now;

			launch(TV_MODEL);
			assert(config_real("display.render_scale") == 0.5);
			now = read_text(origins);
			assert(!strstr(now, "display.render_scale"));
			free(now);
			now = read_text(path);
			assert(strstr(now, "display = { render_scale = 1.0 }\n"));
			free(now);
		}
	}

	/* a line with a key that has non-ASCII characters outside quotes, which tomlc17 R260821 read and R261116 does not: the
	   file's own values still load, the log names the line, the game's changes (the settings it adds, a setting changed
	   from a menu) are written back with the line kept, and a reload reads the same; a line that is not a line of its
	   own (a header, an inline table's key, the middle of a value over lines) or a file TOML rejects for another reason
	   uses the defaults, as it always has, names the line, and is left as it was */
	{
		static const char kept[] = "[display]\nanisotropic_filtering = 8\n\xc3\xbc" "berschrift = 3\n";
		static const struct { const char *text; const char *line; } refused[] = {
			{ "[display]\nanisotropic_filtering = 8\n[audio\n", "(line 3)" },
			{ "[display]\nanisotropic_filtering = 8\n[\xc3\xbc" "ber]\nx = 1\n", "(line 3)" },
			{ "[display]\nanisotropic_filtering = 8\n[d.\xc3\xbc" "ber]\nx = 1\n", "(line 3)" },
			{ "[display]\nanisotropic_filtering = 8\nt = { \xc3\xbc" "ber = 1 }\n", "(line 3)" },
			{ "[display]\nanisotropic_filtering = 8\na = [\n\xc3\xbc" "ber = 1\n]\n", "(line 4)" },
		};
		size_t index;
		char *now;

		fresh();
		write_text(path, kept);
		launch("");
		assert(config_integer("display.anisotropic_filtering") == 8);
		assert(strstr(logged, "config.toml line 3: a key with non-ASCII characters outside quotes is left out"));
		assert(!strstr(logged, "not writing") && !strstr(logged, "using the defaults"));
		/* (the settings the file lacked were added, and the line is still there, with the value that was in the table) */
		now = read_text(path);
		assert(strstr(now, "[display]\nanisotropic_filtering = 8\n\xc3\xbc" "berschrift = 3\n"));
		assert(strstr(now, "display.graphics") || strstr(now, "\ngraphics = "));
		assert(config_text_parse(now, NULL));
		free(now);
		assert(config_write("display.anisotropic_filtering", "2") && file_has(path, "\xc3\xbc" "berschrift = 3\n"));
		launch("");
		assert(config_integer("display.anisotropic_filtering") == 2);
		assert(config_boolean("display.vsync") == config_boolean("display.vsync"));

		for (index = 0; index < sizeof(refused) / sizeof(refused[0]); index++)
		{
			fresh();
			write_text(path, refused[index].text);
			launch("");
			assert(config_integer("display.anisotropic_filtering") != 8);
			assert(strstr(logged, "using the defaults") && strstr(logged, refused[index].line));
			assert(!strstr(logged, "left out"));
			now = read_text(path);
			assert(!strcmp(now, refused[index].text));
			free(now);
		}
	}

	/* a save that fails changes nothing in memory (the file did not take the value either) */
	{
		char before[16], after[16];
		long value;

		fresh();
		launch("");
		value = config_integer("display.anisotropic_filtering");
		snprintf(before, sizeof(before), "%ld", value == 2 ? 4L : 2L);
		snprintf(after, sizeof(after), "%ld", value);
		assert(!chmod(directory, 0555));
		assert(!config_write("display.anisotropic_filtering", before));
		assert(!chmod(directory, 0755));
		assert(config_integer("display.anisotropic_filtering") == value && strcmp(before, after));
		assert(config_write("display.anisotropic_filtering", before) && config_integer("display.anisotropic_filtering") == atol(before));
	}

	/* a launch whose write-back fails (the folder takes no new files) keeps the origins record as it read it: the
	   settings it added at their defaults are not recorded as written, so the next launch that can write adds them
	   again instead of finding a "default" nobody wrote */
	{
		long graphics;

		fresh();
		write_text(path, "[audio]\nvolume = 0.5\n");
		assert(!chmod(directory, 0555));
		launch("");
		graphics = config_setting_index("display.graphics");
		assert(graphics >= 0 && config_states[graphics].origin == _origin_none);
		assert(strstr(logged, "cannot write"));
		assert(!chmod(directory, 0755));
		launch("");
		assert(config_states[graphics].origin == _origin_default && file_has(path, "graphics = "));
	}

	/* every file lock taken above was given back, on the refused, failed and ordinary returns alike */
	assert(config_fake_locks_held == 0);

	/* an iPhone file with headset settings an earlier version wrote: they leave it, a chosen one stays */
	fresh();
	setenv("HALO_HOST_VISIONOS", "0", 1);
	write_text(path, "[display]\n\n# Flat or stereo.\nstereo = \"off\"\nimmersive = true\n");
	write_text(origins, "display.stereo\tdefault\t\"off\"\ndisplay.immersive\tchosen\n");
	launch("");
	assert(!file_has(path, "\nstereo = ") && !file_has(path, "# Flat or stereo.\n") && file_has(path, "\nimmersive = true\n"));
	assert(strstr(logged, "settings: display.immersive in config.toml is not a setting of this device; it is in force as set"));
	unsetenv("HALO_HOST_VISIONOS");
}

/* NETWORK SETUP's cut rows (UPnP, the names' size, the scoreboard's layout and panel, the maps upload limit) are tuning
   settings now, under the names they had. Bug class: a setting leaving the menu loses what a player set. A config.toml
   from before holds each, written by the game as a default or chosen by the player; a default goes, a chosen value
   stays in force, and the default is what every other player gets */
static void check_cut_menu_settings(void)
{
	char *text;

	fresh();
	write_text(path,
		"[network]\n"
		"allow_upnp = true\n"
		"map_seed_upload = 256\n"
		"\n[display]\n"
		"player_name_scale = 1.0\n"
		"scoreboard_team_layout = \"teams\"\n"
		"scoreboard_background = true\n");
	write_text(origins, "network.allow_upnp\tdefault\ttrue\nnetwork.map_seed_upload\tdefault\t256\n"
		"display.player_name_scale\tdefault\t1.0\ndisplay.scoreboard_team_layout\tdefault\t\"teams\"\n"
		"display.scoreboard_background\tdefault\ttrue\n");
	launch("");
	assert(!file_has(path, "\nallow_upnp = ") && !file_has(path, "\nmap_seed_upload = ") &&
		!file_has(path, "\nplayer_name_scale = ") && !file_has(path, "\nscoreboard_team_layout = ") &&
		!file_has(path, "\nscoreboard_background = "));
	assert(config_boolean("network.allow_upnp") && config_integer("network.map_seed_upload") == 256 &&
		config_real("display.player_name_scale") == 1.0 && !strcmp(config_string("display.scoreboard_team_layout"), "teams") &&
		config_boolean("display.scoreboard_background"));

	fresh();
	write_text(path,
		"[network]\n"
		"allow_upnp = false\n"
		"map_seed_upload = 1024\n"
		"\n[display]\n"
		"player_name_scale = 1.5\n"
		"scoreboard_team_layout = \"score\"\n"
		"scoreboard_background = false\n");
	write_text(origins, "network.allow_upnp\tchosen\nnetwork.map_seed_upload\tchosen\n"
		"display.player_name_scale\tchosen\ndisplay.scoreboard_team_layout\tchosen\n"
		"display.scoreboard_background\tchosen\n");
	launch("");
	assert(!config_boolean("network.allow_upnp") && config_integer("network.map_seed_upload") == 1024 &&
		config_real("display.player_name_scale") == 1.5 && !strcmp(config_string("display.scoreboard_team_layout"), "score") &&
		!config_boolean("display.scoreboard_background"));
	text = read_text(path);
	assert(strstr(text, "allow_upnp = false") && strstr(text, "map_seed_upload = 1024") &&
		strstr(text, "player_name_scale = 1.5") && strstr(text, "scoreboard_team_layout = \"score\"") &&
		strstr(text, "scoreboard_background = false"));
	free(text);
	/* the next launch changes nothing */
	text = read_text(path);
	launch("");
	assert(file_has(path, text));
	free(text);
}

/* the renderer's default was OpenGL ES: a Mac's config.toml from before config.origins holds it, written by the game,
   and gets Metal; one marked chosen keeps OpenGL ES */
static void check_renderer_default(void)
{
	fresh();
	write_text(path, "[display]\nrenderer = \"gl\"\n");
	launch("");
	assert(!strcmp(config_string("display.renderer"), "metal") && file_has(path, "\nrenderer = \"metal\"\n"));
	assert(strstr(logged, "settings: display.renderer = \"gl\" in config.toml is a default an earlier version wrote"));
	fresh();
	write_text(path, "[display]\nrenderer = \"gl\"\n");
	write_text(origins, "display.renderer\tchosen\n");
	launch("");
	assert(!strcmp(config_string("display.renderer"), "gl") && file_has(path, "\nrenderer = \"gl\"\n"));
}

/* 0.5.x wrote display.player_names = "all" as the default; the default is now "none" (the Xbox's). A value config.origins
   marks as written by the game follows it, a value the player chose stays, and one with no origins line is the
   player's too */
static void check_player_names_default(void)
{
	/* (a new install records the written default, which is what 0.5.x's installs hold) */
	fresh();
	launch("");
	assert(file_has(origins, "display.player_names\tdefault\t\"none\"\n"));
	fresh();
	write_text(path, "[display]\nplayer_names = \"all\"\n");
	write_text(origins, "display.player_names\tdefault\t\"all\"\n");
	launch("");
	assert(!strcmp(config_string("display.player_names"), "none") && file_has(path, "\nplayer_names = \"none\"\n"));
	assert(file_has(origins, "display.player_names\tdefault\t\"none\"\n"));
	fresh();
	write_text(path, "[display]\nplayer_names = \"all\"\n");
	write_text(origins, "display.player_names\tchosen\n");
	launch("");
	assert(!strcmp(config_string("display.player_names"), "all") && file_has(path, "\nplayer_names = \"all\"\n"));
	fresh();
	write_text(path, "[display]\nplayer_names = \"all\"\n");
	launch("");
	assert(!strcmp(config_string("display.player_names"), "all"));
}

static void check_external(void)
{
	const char *profile = TV_MODEL
		"display.render_scale\t0.8\tclass Phone\t\texternal\n"
		"display.render_scale\t0.6\tmodel Phone\t\texternal\n"
		"display.render_scale\t0.4\tmodel Phone\tcutscene\texternal\n"
		"display.anti_aliasing\tfxaa\tmodel Phone\t\texternal\n";
	char *before, *before_origins, shown[32];
	fresh();
	external_active = 1;
	launch(profile);
	assert(config_real("display.render_scale") == 0.5);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 0.6);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 0.6);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_CUTSCENE) == 0.4);
	assert(config_scene_string("display.anti_aliasing", CONFIG_SCENE_GAMEPLAY, shown, sizeof(shown)));
	assert(!strcmp(shown, "fxaa"));
	assert(file_has(path, "\nrender_scale = 0.5\n"));
	assert(file_has(origins, "display.render_scale\tdefault\t0.5\n"));
	before = read_text(path); before_origins = read_text(origins);
	external_active = 0;
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 0.667);
	external_active = 1;
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 0.6);
	assert(file_has(path, before) && file_has(origins, before_origins));
	free(before); free(before_origins);
	assert(config_write("display.render_scale", "0.9"));
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_CUTSCENE) == 0.9);
	setenv("HALO_RENDER_SCALE", "0.75", 1);
	launch(profile);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_CUTSCENE) == 0.75);
	unsetenv("HALO_RENDER_SCALE");
	external_active = 0;
}

/* a setting of the variable workload alone (display.effect_limits, port_profile_keys.h): a profile's value for the
variable workload is in force while a map is variable and never in the predictable one; a profile cannot set it as its
own value or for a scene class; a chosen value is the value in both */
static void check_variable_only(void)
{
	char text[32];

	fresh();
	launch(TV_MODEL "display.effect_limits\txbox\tmodel Apple TV HD\tvariable\n");
	assert(!strstr(logged, "display.effect_limits outside the variable workload"));
	assert(!config_workload_variable() && halo_effect_limits_raised());
	assert(!strcmp(config_string("display.effect_limits"), "raised"));
	config_workload_set(1, "multiplayer map");
	assert(!halo_effect_limits_raised());
	assert(config_scene_string("display.effect_limits", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "xbox"));
	/* (the setting itself and config.toml keep the default) */
	assert(!strcmp(config_string("display.effect_limits"), "raised") && file_has(path, "\neffect_limits = \"raised\"\n"));
	config_workload_set(0, "campaign");
	assert(halo_effect_limits_raised());
	/* refused as the profile's own value and for a scene class: both workloads keep the default */
	fresh();
	launch(TV_MODEL "display.effect_limits\txbox\tmodel Apple TV HD\n" "display.effect_limits\txbox\tmodel Apple TV HD\tmenu\n");
	assert(strstr(logged, "the device profile sets display.effect_limits outside the variable workload, which it cannot; ignored"));
	assert(halo_effect_limits_raised() && !strcmp(config_string("display.effect_limits"), "raised"));
	config_workload_set(1, "multiplayer map");
	assert(halo_effect_limits_raised());
	config_workload_set(0, "campaign");
	/* a value the player chose is the value in every workload, over the profile's */
	fresh();
	launch(TV_MODEL "display.effect_limits\txbox\tmodel Apple TV HD\tvariable\n");
	assert(config_write("display.effect_limits", "xbox") && !halo_effect_limits_raised());
	config_workload_set(1, "multiplayer map");
	assert(!halo_effect_limits_raised());
	config_workload_set(0, "campaign");
	assert(!halo_effect_limits_raised());
	/* (writing the default back is no choice, as for every setting: the profile's variable value returns) */
	assert(config_write("display.effect_limits", "raised") && halo_effect_limits_raised());
	config_workload_set(1, "multiplayer map");
	assert(!halo_effect_limits_raised());
	config_workload_set(0, "campaign");
}

/* display.encode_thread, the variable workload's other key: scene_class.c hands the host the value of the scene class
in force (host_encode_thread_scene), so that read is "thread" while a map is variable and "off" everywhere else, and
the setting and config.toml keep "off". debug.encode_thread, which gpu_queue_mode_choose puts over it, stays empty. */
static void check_encode_thread_workload(void)
{
	/* a device without a profile, one whose profile turns the thread on, one whose profile tries it for every map */
	static const struct { const char *values; const char *variable; int refused; } cases[] = {
		{ TV_MODEL, "off", 0 },
		{ TV_MODEL "display.encode_thread\tthread\tmodel Apple TV HD\tvariable\n", "thread", 0 },
		{ TV_MODEL "display.encode_thread\tthread\tmodel Apple TV HD\n", "off", 1 },
	};
	static const char refusal[] = "the device profile sets display.encode_thread outside the variable workload, which it cannot; ignored";
	char text[32];

	for (size_t index = 0; index < sizeof(cases) / sizeof(*cases); index++)
	{
		fresh();
		launch(cases[index].values);
		assert(!!strstr(logged, refusal) == cases[index].refused);
		for (int step = 0; step < 3; step++)
		{
			const int variable = step == 1;

			config_workload_set(variable, variable ? "multiplayer map" : "campaign");
			config_scene_string("display.encode_thread", CONFIG_SCENE_GAMEPLAY, text, sizeof(text));
			assert(!strcmp(text, variable ? cases[index].variable : "off"));
			assert(!strcmp(config_string("display.encode_thread"), "off") && !*config_string("debug.encode_thread"));
		}
		assert(!file_has(path, "\nencode_thread = \"thread\"\n"));
	}
	/* a chosen value is the value in both workloads, over the profile's */
	fresh();
	launch(cases[1].values);
	assert(config_write("display.encode_thread", "thread"));
	config_scene_string("display.encode_thread", CONFIG_SCENE_GAMEPLAY, text, sizeof(text));
	assert(!strcmp(text, "thread"));
	config_workload_set(1, "multiplayer map");
	config_scene_string("display.encode_thread", CONFIG_SCENE_GAMEPLAY, text, sizeof(text));
	assert(!strcmp(text, "thread"));
	config_workload_set(0, "campaign");
}

/* display.scene_precision, a profile key for both workloads (port_profile_keys.h): the renderer reads the gameplay value
in force (config_scene_integer, d3d8_device.c scene_precision_wanted), so the profile's own 16 holds in the predictable
workload, its variable 8 while a map is variable, and Hardcore keeps 8 in both (a chosen value winning in every
workload is check_variable_only's and check_workload's) */
static void check_scene_precision_workloads(void)
{
	fresh();
	launch(TV_MODEL "display.scene_precision\t16\tmodel Apple TV HD\n" "display.scene_precision\t8\tmodel Apple TV HD\tvariable\n");
	assert(!strstr(logged, "sets display.scene_precision for the variable workload, which this build cannot"));
	assert(config_scene_integer("display.scene_precision", CONFIG_SCENE_GAMEPLAY) == 16);
	config_workload_set(1, "multiplayer map");
	assert(config_scene_integer("display.scene_precision", CONFIG_SCENE_GAMEPLAY) == 8);
	config_workload_set(0, "campaign");
	assert(config_scene_integer("display.scene_precision", CONFIG_SCENE_GAMEPLAY) == 16);
	assert(config_write("display.graphics", "hardcore"));
	assert(config_scene_integer("display.scene_precision", CONFIG_SCENE_GAMEPLAY) == 8);
	assert(config_write("display.graphics", "enhanced"));
	config_workload_set(1, "multiplayer map");
	assert(config_write("display.graphics", "hardcore"));
	assert(config_scene_integer("display.scene_precision", CONFIG_SCENE_GAMEPLAY) == 8);
	assert(config_write("display.graphics", "enhanced"));
	config_workload_set(0, "campaign");
	assert(config_scene_integer("display.scene_precision", CONFIG_SCENE_GAMEPLAY) == 16);
}

/* the workload context: [variable.display] under the scene classes while a map is variable, the profile's own
values while it is predictable; chosen and environment values win in both, external values over it */
static void check_workload(void)
{
	const char *profile = TV_MODEL
		"display.dynamic_resolution\tfalse\tmodel Apple TV HD\n"
		"display.dynamic_resolution_floor\t960\tmodel Apple TV HD\n"
		"display.dynamic_resolution\ttrue\tmodel Apple TV HD\tvariable\n"
		"display.dynamic_resolution_floor\t540\tmodel Apple TV HD\tvariable\n"
		"display.render_scale\t0.4\tmodel Apple TV HD\tvariable\n"
		"display.shadow_map_size\t256\tmodel Apple TV HD\tvariable\n"
		"display.anti_aliasing\tfxaa\tmodel Apple TV HD\tvariable\n"
		"display.frame_rate\t30\tmodel Apple TV HD\tvariable\n"
		/* (not a PROFILE_VARIABLE setting: refused) */
		"display.anisotropic_filtering\t4\tmodel Apple TV HD\tvariable\n";
	char text[256];
	unsigned long changes;

	fresh();
	launch(profile);
	assert(strstr(logged, "sets display.anisotropic_filtering for the variable workload, which this build cannot; ignored"));
	assert(config_integer("display.anisotropic_filtering") == 16);
	/* predictable: the profile's own values */
	assert(!config_workload_variable());
	assert(!config_scene_boolean("display.dynamic_resolution", CONFIG_SCENE_GAMEPLAY));
	assert(config_scene_integer("display.dynamic_resolution_floor", CONFIG_SCENE_GAMEPLAY) == 960);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 0.5);
	assert(config_scene_integer("display.shadow_map_size", CONFIG_SCENE_GAMEPLAY) == 128);
	assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)));
	assert(strstr(logged, "settings: display.dynamic_resolution_floor = 960 [model Apple TV HD] over 540 [default]; "
		"variable 540 [model Apple TV HD]"));
	assert(strstr(logged, "settings: display.shadow_map_size = 128 [default]; variable 256 [model Apple TV HD]"));
	/* the variable value is readable while the map is predictable (the server browser's FPS target); only
	string settings are readable this way */
	assert(config_variable_string("display.frame_rate", text, sizeof(text)) && !strcmp(text, "30"));
	assert(config_variable_string("display.anti_aliasing", text, sizeof(text)) && !strcmp(text, "fxaa"));
	assert(!config_variable_string("display.render_scale", text, sizeof(text)));
	/* the map becomes variable: once, logged, config_changes advances */
	changes = config_changes();
	logged[0] = 0;
	assert(config_workload_set(1, "multiplayer map"));
	assert(config_changes() == changes + 1 && config_workload_variable());
	assert(strstr(logged, "workload: variable (multiplayer map): ") &&
		strstr(logged, "display.dynamic_resolution true [model Apple TV HD]") &&
		strstr(logged, "display.shadow_map_size 256 [model Apple TV HD]"));
	assert(!config_workload_set(1, "multiplayer map") && config_changes() == changes + 1);
	assert(config_scene_boolean("display.dynamic_resolution", CONFIG_SCENE_GAMEPLAY));
	assert(config_scene_integer("display.dynamic_resolution_floor", CONFIG_SCENE_GAMEPLAY) == 540);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 0.4);
	assert(config_scene_integer("display.shadow_map_size", CONFIG_SCENE_GAMEPLAY) == 256);
	assert(config_scene_string("display.anti_aliasing", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "fxaa"));
	/* (a context's frame rate is held, as a scene class's is) */
	assert(config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "30"));
	/* the setting itself and config.toml keep the predictable value */
	assert(config_real("display.render_scale") == 0.5 && file_has(path, "\nrender_scale = 0.5\n"));
	assert(file_has(path, "\nshadow_map_size = 128\n"));
	/* a scene class's own value lies over the variable one; without one, the class takes the variable value */
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 0.667);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_CUTSCENE) == 0.5);
	assert(config_scene_integer("display.shadow_map_size", CONFIG_SCENE_CUTSCENE) == 256);
	assert(config_scene_describe(CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) &&
		strstr(text, "display.render_scale 0.4 [model Apple TV HD, variable]"));
	/* an external display's value lies over the variable one */
	external_active = 1;
	launch(TV_MODEL "display.render_scale\t0.4\tmodel Apple TV HD\tvariable\n"
		"display.render_scale\t0.6\tmodel Phone\t\texternal\n");
	config_workload_set(1, "online co-op");
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 0.6);
	external_active = 0;
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 0.4);
	/* a value the player chose is the value in every workload */
	assert(config_write("display.render_scale", "0.9"));
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 0.9);
	/* and the environment's */
	setenv("HALO_SHADOW_MAP_SIZE", "256", 1);
	launch(profile);
	config_workload_set(1, "split screen");
	assert(config_scene_integer("display.shadow_map_size", CONFIG_SCENE_GAMEPLAY) == 256);
	unsetenv("HALO_SHADOW_MAP_SIZE");
	/* back to predictable (the main menu, a campaign map) */
	assert(config_workload_set(0, "main menu") && !config_workload_variable());
	assert(strstr(logged, "workload: predictable (main menu): "));
	assert(config_scene_integer("display.dynamic_resolution_floor", CONFIG_SCENE_GAMEPLAY) == 960);
	/* a profile applied at a level load replaces the variable values with its own */
	fresh();
	launch(profile);
	config_workload_set(1, "enemy multiplier");
	assert(config_profile_apply_snapshot("display.shadow_map_size\t256\tmodel Apple TV HD\tvariable\n", "test",
		CONFIG_PROFILE_LEVEL_LOAD, 0));
	assert(config_scene_integer("display.shadow_map_size", CONFIG_SCENE_GAMEPLAY) == 256);
	/* (a hot setting's variable value the snapshot lacks is gone at a later break) */
	assert(config_profile_apply_snapshot("display.render_height\t1080\tclass Apple TV\n", "test", CONFIG_PROFILE_LOCAL_DEATH, 0));
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_GAMEPLAY) == 1.0);
	config_workload_set(0, "main menu");
}

/* The map-load fallback reaches scene_frame_rate through the contextual string resolver. */
static void check_workload_frame_rate(void)
{
	char text[32], snapshot[8192];
	unsigned long changes;

	fresh();
	launch(TV_MODEL "display.frame_rate\t60\tmodel TV\tvariable\n");
	assert(config_integer("network.full_rate_players") == 0);
	config_workload_set_limited(1, 1, "multiplayer map; above 32 at full rate: 30 fps");
	assert(config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "30"));
	assert(config_scene_string("display.frame_rate", CONFIG_SCENE_CUTSCENE, text, sizeof(text)) && !strcmp(text, "60"));
	assert(!strcmp(config_string("display.frame_rate"), "display"));
	config_profile_settings_text(snapshot, sizeof(snapshot));
	assert(strstr(snapshot, "display.frame_rate = \"30\""));
	changes = config_changes();
	assert(!config_workload_set_limited(1, 1, "next multiplayer map") && config_changes() == changes);
	assert(config_workload_set_limited(1, 0, "small multiplayer map"));
	assert(config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "60"));
	config_workload_set_limited(1, 1, "large multiplayer map");
	assert(config_write("display.frame_rate", "120"));
	assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "120"));
	setenv("HALO_FRAME_RATE", "unlimited", 1);
	launch(TV_MODEL);
	config_workload_set_limited(1, 1, "large multiplayer map");
	assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "unlimited"));
	unsetenv("HALO_FRAME_RATE");
	fresh();
	launch(TV_MODEL);
	config_workload_set_limited(1, 1, "large multiplayer map");
	assert(config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "30"));
	/* the runtime drop to 30 turns smooth motion off in gameplay and leaves the menus' */
	assert(!config_smooth_motion(CONFIG_SCENE_GAMEPLAY) && config_smooth_motion(CONFIG_SCENE_MENU));
	config_workload_set(0, "main menu");
	assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "display"));
	assert(config_smooth_motion(CONFIG_SCENE_GAMEPLAY));
	/* A 30-only profile keeps its measured rate on either side of its player threshold. The warning uses
	full_rate_players independently of this cap (menu_functions.c, player_capacity_exceeded). */
	fresh();
	launch(TV_MODEL "display.frame_rate\t30\tmodel TV\n"
		"network.full_rate_players\t16\tmodel TV\n");
	assert(config_integer("network.full_rate_players") == 16);
	for (int limited = 0; limited <= 1; limited++)
	{
		config_workload_set_limited(1, limited, "30-only multiplayer map");
		/* False means the copied string is the base cap, which frame_rate_flags applies. */
		assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "30"));
		assert(!strcmp(config_string("display.frame_rate"), "30"));
	}
	/* Choosing 60 differs from this profile's base 30, so it is an explicit player value. */
	assert(config_write("display.frame_rate", "60"));
	assert(config_explicit("display.frame_rate"));
	assert(config_states[config_setting_index("display.frame_rate")].source == _source_file);
	assert(config_workload_is_variable && config_workload_hold_30);
	assert(!config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "60"));
	/* The same boundary applies when only multiplayer uses 30 fps. */
	fresh();
	launch(TV_MODEL "display.frame_rate\t60\tmodel TV\n"
		"display.frame_rate\t30\tmodel TV\tvariable\n"
		"network.full_rate_players\t16\tmodel TV\n");
	for (int limited = 0; limited <= 1; limited++)
	{
		config_workload_set_limited(1, limited, "30-only multiplayer map");
		assert(config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "30"));
		assert(!config_smooth_motion(CONFIG_SCENE_GAMEPLAY));
	}
}

/* the SMOOTH MOTION row is gone: display.interpolation is a testing override, "auto", "on" or "off". A boolean line
from the old row is dropped (it reads as "auto"); a text value is honored, and the game never writes the setting */
static void check_smooth_motion_migration(void)
{
	/* a file from the old menu, either value: the line goes, the rest of the file stays, the origin is forgotten */
	for (int value = 0; value < 2; value++)
	{
		fresh();
		write_text(path, value ? "[display]\ninterpolation = true\nshadow_map_size = 256\n" :
			"[display]\ninterpolation = false\nshadow_map_size = 256\n");
		write_text(origins, "display.interpolation\tchosen\n");
		launch("");
		assert(!file_has(path, "interpolation") && file_has(path, "\nshadow_map_size = 256\n"));
		assert(!file_has(origins, "display.interpolation") && !config_explicit("display.interpolation"));
		assert(strstr(logged, "removed display.interpolation"));
		assert(!strcmp(config_string("display.interpolation"), "auto") && config_smooth_motion(CONFIG_SCENE_GAMEPLAY));
		/* (a second launch has nothing to remove) */
		launch("");
		assert(!strstr(logged, "removed display.interpolation"));
	}
	/* a text value stays and is explicit: the testing override, either way, whatever the frame rate */
	write_text(path, "[display]\ninterpolation = \"off\"\nshadow_map_size = 256\n");
	launch("");
	assert(file_has(path, "\ninterpolation = \"off\"\n") && config_explicit("display.interpolation"));
	assert(!strstr(logged, "removed display.interpolation") && !config_smooth_motion(CONFIG_SCENE_GAMEPLAY));
	write_text(path, "[display]\ninterpolation = \"on\"\nframe_rate = \"30\"\nshadow_map_size = 256\n");
	launch("");
	assert(file_has(path, "\ninterpolation = \"on\"\n") && config_smooth_motion(CONFIG_SCENE_GAMEPLAY));
	/* "auto" written by hand is the default, which the game drops from the file like any tuning default */
	write_text(path, "[display]\ninterpolation = \"auto\"\nframe_rate = \"30\"\nshadow_map_size = 256\n");
	launch("");
	assert(!config_smooth_motion(CONFIG_SCENE_GAMEPLAY));
	/* a first launch writes no line for it (a tuning value) */
	fresh();
	launch("");
	assert(!file_has(path, "interpolation") && !config_explicit("display.interpolation"));
	assert(!strcmp(config_string("display.interpolation"), "auto"));
	/* the effective state follows the frame rate in force, and the performance reports record it, not the setting */
	{
		char json[CONFIG_GRAPHICS_MAXIMUM_BYTES];
		static const struct { const char *rate; int on; } rates[] = {
			{ "display", 1 }, { "unlimited", 1 }, { "120", 1 }, { "60", 1 }, { "30", 0 },
		};

		for (size_t index = 0; index < sizeof(rates) / sizeof(rates[0]); index++)
		{
			assert(config_write("display.frame_rate", rates[index].rate));
			assert(config_smooth_motion(CONFIG_SCENE_GAMEPLAY) == rates[index].on);
			assert(!strcmp(config_string("display.interpolation"), "auto"));   /* (the setting itself is still its default) */
			assert(config_graphics_settings_json(CONFIG_SCENE_GAMEPLAY, json, sizeof(json)));
			assert(strstr(json, rates[index].on ? "\"display.interpolation\":true" : "\"display.interpolation\":false"));
			{
				struct game_perf_graphics_snapshot snapshot;
				int found = 0;

				assert(config_graphics_settings_snapshot(CONFIG_SCENE_GAMEPLAY, &snapshot));
				for (unsigned entry = 0; entry < snapshot.count; entry++)
					if (!strcmp(snapshot.entries[entry].name, "display.interpolation"))
					{
						found = 1;
						assert((snapshot.entries[entry].value.boolean != 0) == rates[index].on);
					}
				assert(found);
			}
		}
		/* the testing override wins at a 30 cap, and the report then records it */
		setenv("HALO_INTERPOLATION", "on", 1);
		launch("");
		assert(config_write("display.frame_rate", "30") && config_explicit("display.interpolation"));
		assert(config_smooth_motion(CONFIG_SCENE_GAMEPLAY));
		unsetenv("HALO_INTERPOLATION");
	}
	/* the menus never offer it: it is not a profile setting either */
	assert(!config_is_profile_setting((size_t)config_setting_index("display.interpolation")));
}

/* display.effect_resolution was a boolean beside display.mirror_resolution: the saved choice carries over */
static void check_effect_resolution_migration(void)
{
	static const struct { const char *effect, *mirror, *expected; int still_default; } cases[] = {
		{ "false", "\"half\"", "xbox", 0 }, { "false", "\"full\"", "xbox", 0 },
		{ "true", "\"half\"", "half", 1 }, { "true", "\"full\"", "full", 0 },
	};
	char text[256];
	size_t index;

	for (index = 0; index < sizeof(cases) / sizeof(cases[0]); index++)
	{
		fresh();
		snprintf(text, sizeof(text), "[display]\neffect_resolution = %s\nmirror_resolution = %s\nshadow_map_size = 256\n",
			cases[index].effect, cases[index].mirror);
		write_text(path, text);
		launch("");
		assert(!strcmp(config_string("display.effect_resolution"), cases[index].expected));
		snprintf(text, sizeof(text), "\neffect_resolution = \"%s\"\n", cases[index].expected);
		assert(file_has(path, text) && !file_has(path, "mirror_resolution") && file_has(path, "\nshadow_map_size = 256\n"));
		assert(strstr(logged, "display.effect_resolution is now") && !strstr(logged, "unknown setting"));
		assert(file_has(origins, cases[index].still_default ? "display.effect_resolution\tdefault\t\"half\"\n" :
			"display.effect_resolution\tchosen\n"));
		/* (a second launch finds nothing to migrate) */
		launch("");
		assert(!strcmp(config_string("display.effect_resolution"), cases[index].expected) && !strstr(logged, "is now"));
	}
	/* with a stale origins line from the boolean, and the mirror line absent */
	fresh();
	write_text(path, "[display]\neffect_resolution = false\n");
	write_text(origins, "display.effect_resolution\tdefault\ttrue\n");
	launch("");
	assert(!strcmp(config_string("display.effect_resolution"), "xbox") && file_has(origins, "display.effect_resolution\tchosen\n"));
	/* a full mirror without an effect_resolution line (the boolean's default was true): "full", said in the log */
	fresh();
	write_text(path, "[display]\nmirror_resolution = \"full\"\nshadow_map_size = 256\n");
	launch("");
	assert(!strcmp(config_string("display.effect_resolution"), "full"));
	assert(file_has(path, "\neffect_resolution = \"full\"\n") && !file_has(path, "mirror_resolution"));
	assert(strstr(logged, "display.effect_resolution is now \"full\" (was unset, with display.mirror_resolution full)"));
	assert(file_has(origins, "display.effect_resolution\tchosen\n"));
	launch("");
	assert(!strcmp(config_string("display.effect_resolution"), "full") && !strstr(logged, "is now"));
	/* a half mirror alone was the default: the line goes, and the default stays */
	fresh();
	write_text(path, "[display]\nmirror_resolution = \"half\"\nshadow_map_size = 256\n");
	launch("");
	assert(!strcmp(config_string("display.effect_resolution"), "half") && !file_has(path, "mirror_resolution"));
}


/* the graphics mode (port_graphics_modes.h): a layer over the player's choices, the profile and its scene and
variable values, under the environment; the stored values kept for when it changes back */
static void check_graphics_modes(void)
{
	char text[64];
	const char *variable = TV_MODEL "display.render_height\t900\tmodel Apple TV HD\tvariable\n"
		"display.dynamic_resolution\ttrue\tmodel Apple TV HD\tvariable\n"
		"display.specular_light_limit\t2\tmodel Apple TV HD\n" "display.clutter_distance\t40\tmodel Apple TV HD\n";
	size_t row;

	/* every row of the table names a setting, and display.graphics is no profile key */
	for (row = 0; row < NUMBER_OF_GRAPHICS_MODE_SETTINGS; row++)
		assert(config_setting_index(graphics_mode_settings[row].name) >= 0);
	assert(config_setting_index("display.graphics") >= 0 && !config_is_profile_setting((size_t)config_setting_index("display.graphics")));

	/* a first launch: Enhanced, written as a default, replacing nothing */
	fresh();
	launch(variable);
	assert(!strcmp(config_string("display.graphics"), "enhanced") && config_graphics_mode() == GRAPHICS_MODE_ENHANCED);
	assert(file_has(path, "\ngraphics = \"enhanced\"\n") && file_has(origins, "display.graphics\tdefault\t\"enhanced\"\n"));
	assert(config_integer("display.render_height") == 1080 && config_real("display.render_scale") == 0.5);
	assert(config_integer("display.specular_light_limit") == 2 && !config_graphics_replaces("display.render_height"));
	assert(config_write("display.first_person_legs", "true") && config_boolean("display.first_person_legs"));
	assert(config_write("display.anti_aliasing", "smaa") && !strcmp(config_string("display.anti_aliasing"), "smaa"));
	/* (prop shadows are on by default, in Enhanced) */
	assert(config_boolean("display.shadow_props"));

	/* Classic: the additions off, even one the player turned on; everything else as before */
	assert(config_write("display.graphics", "classic") && config_graphics_mode() == GRAPHICS_MODE_CLASSIC);
	assert(strstr(logged, "graphics: classic (was enhanced)"));
	assert(!config_boolean("display.first_person_legs") && !strcmp(config_graphics_replaces("display.first_person_legs"), "classic"));
	assert(!config_boolean("display.shadow_props") && !strcmp(config_graphics_replaces("display.shadow_props"), "classic"));
	assert(!strcmp(config_graphics_replaces("display.ambient_occlusion"), "classic"));
	assert(!strcmp(config_string("display.anti_aliasing"), "smaa") && config_integer("display.render_height") == 1080);
	assert(file_has(path, "\nfirst_person_legs = true\n"));

	/* Hardcore: the Xbox's 640x480 at 30 over the profile, its scene classes, the variable context and the
	player's own choices */
	assert(config_write("display.graphics", "hardcore") && config_graphics_mode() == GRAPHICS_MODE_HARDCORE);
	assert(config_integer("display.render_height") == 480 && config_integer("display.screen_width") == 640);
	assert(config_real("display.render_scale") == 1.0 && config_scene_real("display.render_scale", CONFIG_SCENE_MENU) == 1.0);
	assert(config_scene_real("display.render_scale", CONFIG_SCENE_CUTSCENE) == 1.0);
	assert(!strcmp(config_string("display.frame_rate"), "30") && !strcmp(config_string("display.interpolation"), "off"));
	assert(!config_smooth_motion(CONFIG_SCENE_GAMEPLAY) && !config_smooth_motion(CONFIG_SCENE_CUTSCENE));
	assert(!config_boolean("display.dynamic_resolution") && !config_boolean("display.direct_camera"));
	assert(!strcmp(config_string("display.anti_aliasing"), "off") && config_integer("display.anisotropic_filtering") == 1);
	assert(!config_boolean("display.upscaled_textures") && !config_reload_boolean("display.upscaled_textures"));
	assert(!config_boolean("display.high_res_hud") && !config_boolean("display.native_hud") && !config_boolean("game.enhanced_animations"));
	assert(!strcmp(config_string("display.effect_resolution"), "xbox") && !strcmp(config_string("display.model_lod"), "auto"));
	assert(config_boolean("debug.split_screen_hud") && !strcmp(config_string("debug.shadow_blur"), "xbox"));
	/* (the profile's cost caps lifted) */
	assert(config_integer("display.specular_light_limit") == 0 && config_real("display.clutter_distance") == 0.0);
	assert(!strcmp(config_graphics_replaces("display.render_height"), "hardcore") && !config_graphics_replaces("display.vsync"));
	config_workload_set(1, "probe");
	assert(config_scene_integer("display.render_height", CONFIG_SCENE_GAMEPLAY) == 480);
	assert(!config_scene_boolean("display.dynamic_resolution", CONFIG_SCENE_GAMEPLAY));
	assert(config_scene_string("display.frame_rate", CONFIG_SCENE_GAMEPLAY, text, sizeof(text)) && !strcmp(text, "30"));
	config_workload_set(0, "probe");
	external_active = 1;
	assert(config_scene_integer("display.render_height", CONFIG_SCENE_MENU) == 480);
	external_active = 0;
	/* reports show what drew the frame */
	{
		char json[CONFIG_GRAPHICS_MAXIMUM_BYTES];

		assert(config_graphics_settings_json(CONFIG_SCENE_GAMEPLAY, json, sizeof(json)));
		assert(strstr(json, "\"display.graphics\":\"hardcore\"") && strstr(json, "\"display.render_height\":480"));
	}
	/* a choice made in Hardcore is stored, and in force once the mode changes back */
	assert(config_write("display.anti_aliasing", "fxaa") && !strcmp(config_string("display.anti_aliasing"), "off"));
	assert(file_has(path, "\nanti_aliasing = \"fxaa\"\n") && file_has(origins, "display.anti_aliasing\tchosen\n"));

	/* head-tracked stereo: Hardcore acts as Classic */
	config_graphics_head_stereo(1);
	assert(config_graphics_mode() == GRAPHICS_MODE_CLASSIC && config_integer("display.render_height") == 1080);
	assert(!config_boolean("display.first_person_legs"));
	config_graphics_head_stereo(0);
	assert(config_integer("display.render_height") == 480);

	/* the mode lasts across launches; the environment wins over it */
	launch(variable);
	assert(config_graphics_mode() == GRAPHICS_MODE_HARDCORE && config_integer("display.render_height") == 480);
	assert(file_has(origins, "display.graphics\tchosen\n"));
	setenv("HALO_RENDER_HEIGHT", "720", 1);
	setenv("HALO_ANTI_ALIASING", "smaa", 1);
	launch(variable);
	assert(config_integer("display.render_height") == 720 && config_scene_integer("display.render_height", CONFIG_SCENE_MENU) == 720);
	assert(!strcmp(config_string("display.anti_aliasing"), "smaa") && !config_graphics_replaces("display.anti_aliasing"));
	assert(config_real("display.render_scale") == 1.0);
	unsetenv("HALO_RENDER_HEIGHT");
	unsetenv("HALO_ANTI_ALIASING");
	setenv("HALO_GRAPHICS", "enhanced", 1);
	launch(variable);
	assert(config_graphics_mode() == GRAPHICS_MODE_ENHANCED && !strcmp(config_string("display.anti_aliasing"), "fxaa"));
	unsetenv("HALO_GRAPHICS");
	/* a benchmark suite measures Enhanced whatever the player plays in, unless its environment names a mode */
	setenv("HALO_BENCHMARK_SUITE", "quick", 1);
	launch(variable);
	assert(config_graphics_mode() == GRAPHICS_MODE_ENHANCED && config_integer("display.render_height") == 1080);
	assert(strstr(logged, "graphics: a benchmark suite draws enhanced (display.graphics is hardcore)"));
	/* (the report records the mode that drew, not the stored one) */
	assert(!strcmp(config_string("display.graphics"), "enhanced"));
	{
		char json[CONFIG_GRAPHICS_MAXIMUM_BYTES];

		assert(config_graphics_settings_json(CONFIG_SCENE_GAMEPLAY, json, sizeof(json)));
		assert(strstr(json, "\"display.graphics\":\"enhanced\"") && strstr(json, "\"display.render_height\":1080"));
	}
	setenv("HALO_GRAPHICS", "classic", 1);
	launch(variable);
	assert(config_graphics_mode() == GRAPHICS_MODE_CLASSIC);
	unsetenv("HALO_GRAPHICS");
	unsetenv("HALO_BENCHMARK_SUITE");

	/* back to Enhanced: every stored value in force again */
	launch(variable);
	assert(config_write("display.graphics", "enhanced") && config_integer("display.render_height") == 1080);
	assert(!strcmp(config_string("display.anti_aliasing"), "fxaa") && config_boolean("display.first_person_legs"));
	assert(config_integer("display.specular_light_limit") == 2 && config_boolean("display.upscaled_textures") == 0);

	/* a mode this build does not know (a newer build's): Enhanced, and said */
	assert(config_write("display.graphics", "rt") && config_graphics_mode() == GRAPHICS_MODE_ENHANCED);
	assert(!strcmp(config_string("display.graphics"), "enhanced") && !config_graphics_replaces("display.graphics"));
	assert(strstr(logged, "graphics: display.graphics \"rt\" is no mode this build has; drawing enhanced"));
	launch(variable);
	assert(config_graphics_mode() == GRAPHICS_MODE_ENHANCED && file_has(path, "\ngraphics = \"rt\"\n"));
	fresh();
}

int main(void)
{
	if (!test_mkdtemp(directory, sizeof(directory), "config-origins-probe"))
	{
		perror("mkdtemp");
		return 1;
	}
	setenv("HALO_DATA_ROOT", directory, 1);
	snprintf(path, sizeof(path), "%s/config.toml", directory);
	snprintf(origins, sizeof(origins), "%s/config.origins", directory);
	check_first_launch();
	check_profile_changes();
	check_reload();
	check_old_install();
	check_renderer_default();
	check_player_names_default();
	check_tools();
	check_menus();
	check_environment_and_refusals();
	check_scenes();
	check_changed_default();
	check_tiers();
	check_cut_menu_settings();
	check_external();
	check_workload();
	check_variable_only();
	check_encode_thread_workload();
	check_scene_precision_workloads();
	check_workload_frame_rate();
	check_effect_resolution_migration();
	check_smooth_motion_migration();
	check_graphics_modes();
	fresh();
	rmdir(directory);
	puts("PASS: settings layers: default, device profile, a chosen value, the environment; config.origins; scene classes; workload contexts; graphics modes; setting tiers");
	return 0;
}
