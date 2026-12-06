/*
CAPTURE_SETTINGS.H

The settings the Metal backend reads itself, outside the backend table, which a render capture records and a replay
must read the same (gpu_capture.h; host_gpu_dispatch.c writes them into a capture's header as "set.NAME=VALUE",
host_render_replay.c compares them). Each comes with the way the backend reads it and the value it falls back on, so
both sides compare what the backend would use, not the text of config.toml: a key the game wrote as its default (0)
and a key that is absent (the default, 0) are the same setting. A setting the backend starts to read belongs here;
tools/test_render_replay.py holds gpu_metal.m's reads against this list.
*/

#ifndef CAPTURE_SETTINGS_H
#define CAPTURE_SETTINGS_H

#include "../../linux/src/config_text_false.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum capture_setting_kind
{
	CAPTURE_SETTING_TEXT,    /* host_config_string */
	CAPTURE_SETTING_BOOLEAN, /* host_config_boolean */
	CAPTURE_SETTING_REAL     /* host_config_real */
};

struct capture_setting
{
	const char *name;
	enum capture_setting_kind kind;
	/* the backend's fallback, as text ("true"/"false" for a boolean) */
	const char *fallback;
};

/* (debug.hdr_ceiling's fallback is HDR_CEILING, port/linux/src/hdr_light.h; the test holds the two together) */
static const struct capture_setting capture_backend_settings[] = {
	{ "debug.scene_format", CAPTURE_SETTING_TEXT, "" },
	{ "debug.output_format", CAPTURE_SETTING_TEXT, "" },
	{ "debug.metal_scene_park", CAPTURE_SETTING_BOOLEAN, "true" },
	{ "debug.visibility_any_sample", CAPTURE_SETTING_BOOLEAN, "false" },
	{ "debug.texture_astc", CAPTURE_SETTING_TEXT, "auto" },
	{ "debug.present_dither", CAPTURE_SETTING_TEXT, "auto" },
	{ "debug.precision_ramp", CAPTURE_SETTING_BOOLEAN, "false" },
	{ "debug.stencil_views", CAPTURE_SETTING_BOOLEAN, "true" },
	{ "debug.traced_shadows_refit", CAPTURE_SETTING_BOOLEAN, "true" },
	{ "debug.rate_map_test", CAPTURE_SETTING_BOOLEAN, "false" },
	{ "debug.frame_load_gpu", CAPTURE_SETTING_REAL, "0" },
	{ "display.scene_precision", CAPTURE_SETTING_TEXT, "" },
	{ "display.frames_in_flight", CAPTURE_SETTING_TEXT, "" },
	{ "display.frame_source", CAPTURE_SETTING_TEXT, "" },
	{ "display.late_start", CAPTURE_SETTING_TEXT, "" },
	{ "display.frame_spacing", CAPTURE_SETTING_BOOLEAN, "true" },
	{ "display.frame_deadline", CAPTURE_SETTING_BOOLEAN, "true" },
	{ "debug.hdr_ceiling", CAPTURE_SETTING_REAL, "3" },
	{ "debug.hdr_headroom", CAPTURE_SETTING_REAL, "0" },
};

#define CAPTURE_SETTINGS (sizeof(capture_backend_settings) / sizeof(capture_backend_settings[0]))

/* the value the backend uses, as text, for a setting whose config text (host_config_string with an empty fallback,
or a capture header's recorded value) is TEXT: the fallback when it is empty; a boolean as "true" or "false"; a
number in one spelling ("0", "0.0" and "0e0" are "0") */
static inline void capture_setting_effective(const struct capture_setting *setting, const char *text, char *out, size_t size)
{
	if (!text[0])
		text = setting->fallback;
	switch (setting->kind)
	{
	case CAPTURE_SETTING_BOOLEAN:
		snprintf(out, size, "%s", config_text_is_false(text) ? "false" : "true");
		break;
	case CAPTURE_SETTING_REAL:
		snprintf(out, size, "%.9g", atof(text));
		break;
	default:
		snprintf(out, size, "%s", text);
		break;
	}
}

/* the setting named NAME, or NULL */
static inline const struct capture_setting *capture_setting_named(const char *name)
{
	size_t index;

	for (index = 0; index < CAPTURE_SETTINGS; index++)
		if (!strcmp(capture_backend_settings[index].name, name))
			return &capture_backend_settings[index];
	return NULL;
}

/* The frame rate cap the recorded run had (host_frame_rate_profile's argument: 0 the display's pace, -1 unlimited, else
a cap), from a capture header's "frame_rate=N" line (N as gpu_initialize's GPU_INITIALIZE_FRAME_RATE_SHIFT bits hold
it: 0 the display, 0xffff unlimited); OVERRIDE ("display", "unlimited", a number, or NULL or "recorded" for the
header's) replaces it. CAPTURE_NO_FRAME_RATE when neither says: a header from before the line. */
#define CAPTURE_NO_FRAME_RATE (-2)
static inline int capture_frame_rate(const char *text, const char *override)
{
	const char *line;
	unsigned recorded;

	if (override && *override && strcmp(override, "recorded"))
	{
		if (!strcmp(override, "display"))
			return 0;
		if (!strcmp(override, "unlimited"))
			return -1;
		return atoi(override) > 0 && atoi(override) <= 1000 ? atoi(override) : CAPTURE_NO_FRAME_RATE;
	}
	for (line = text; line && *line; line = strchr(line, '\n') ? strchr(line, '\n') + 1 : NULL)
		if (!strncmp(line, "frame_rate=", 11) && sscanf(line + 11, "%u", &recorded) == 1)
			return recorded == 0xffffu ? -1 : recorded <= 1000 ? (int)recorded : CAPTURE_NO_FRAME_RATE;
	return CAPTURE_NO_FRAME_RATE;
}

#endif
