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
#include "../../linux/src/config_number_text.h"
#include "../../linux/src/gpu.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum capture_setting_kind
{
	CAPTURE_SETTING_TEXT,    /* host_config_string */
	CAPTURE_SETTING_BOOLEAN, /* host_config_boolean */
	CAPTURE_SETTING_REAL,    /* host_config_real */
	CAPTURE_SETTING_INTEGER  /* host_config_integer */
};

struct capture_setting
{
	const char *name;
	enum capture_setting_kind kind;
	/* the backend's fallback, as text ("true"/"false" for a boolean) */
	const char *fallback;
};

/* (debug.hdr_ceiling's fallback is HDR_CEILING, port/linux/src/hdr_light.h, and display.late_start_rate's
FRAME_PACER_EXTENDED_RATE, frame_pacer.h; the tests hold each pair together) */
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
	{ "display.late_start_rate", CAPTURE_SETTING_INTEGER, "60" },
	{ "debug.frame_load_cpu", CAPTURE_SETTING_REAL, "0" },
	{ "debug.frame_load_every", CAPTURE_SETTING_REAL, "0" },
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
		config_number_print(out, size, 9, config_number(text));
		break;
	case CAPTURE_SETTING_INTEGER:
		snprintf(out, size, "%ld", strtol(text, NULL, 10));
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

/* a capture header's "KEY=VALUE" line's value, into OUT; 0 when the header has no such line */
static inline int capture_header_value(const char *header, const char *key, char *out, size_t size)
{
	size_t length = strlen(key);
	const char *line, *end;

	for (line = header; line && *line; line = strchr(line, '\n') ? strchr(line, '\n') + 1 : NULL)
	{
		if (strncmp(line, key, length) || line[length] != '=')
			continue;
		end = strchr(line, '\n');
		if (!end)
			end = line + strlen(line);
		snprintf(out, size, "%.*s", (int)(end - line - length - 1), line + length + 1);
		return 1;
	}
	return 0;
}

/* reads a setting's config text (host_config_string with an empty fallback, in the app) */
typedef void (*capture_setting_reader)(void *context, const char *name, char *out, size_t size);
/* the app's reader (host_gpu_dispatch.c), for the capture and the replay alike */
void capture_settings_config_read(void *context, const char *name, char *out, size_t size);

/* a capture header's settings: "set.NAME=VALUE" a line for each, appended to TEXT, VALUE as the backend uses it */
static inline void capture_settings_describe(char *text, size_t size, capture_setting_reader read, void *context)
{
	size_t index, used;

	for (index = 0; index < CAPTURE_SETTINGS; index++)
	{
		char value[256], effective[256];

		read(context, capture_backend_settings[index].name, value, sizeof(value));
		capture_setting_effective(&capture_backend_settings[index], value, effective, sizeof(effective));
		used = strlen(text);
		snprintf(text + used, size - used, "set.%s=%s\n", capture_backend_settings[index].name, effective);
	}
}

/* whether a setting recorded as RECORDED reads the same as NOW: as the backend uses each, for a listed name (a
capture whose run had the default written out, "0", and a launch without the key, "", agree); as text otherwise.
RECORDED and NOW, resolved, go to the two outputs (each 256 bytes) for the log */
static inline int capture_setting_same(const char *name, const char *recorded, const char *now, char *recorded_out, char *now_out)
{
	const struct capture_setting *setting = capture_setting_named(name);

	if (setting)
	{
		capture_setting_effective(setting, recorded, recorded_out, 256);
		capture_setting_effective(setting, now, now_out, 256);
	}
	else
	{
		snprintf(recorded_out, 256, "%s", recorded);
		snprintf(now_out, 256, "%s", now);
	}
	return !strcmp(recorded_out, now_out);
}

/* how many of this build's settings that HEADER recorded ("set.NAME=VALUE") read otherwise through READ now; REPORT
(or NULL) gets each. A setting the header does not hold (a capture from before it was listed) is not compared */
static inline unsigned capture_settings_differ(const char *header, capture_setting_reader read, void *context,
	void (*report)(void *context, const char *name, const char *recorded, const char *now))
{
	unsigned differ = 0;
	size_t index;

	for (index = 0; index < CAPTURE_SETTINGS; index++)
	{
		const char *name = capture_backend_settings[index].name;
		char key[128], recorded[256], now[256], recorded_used[256], now_used[256];

		snprintf(key, sizeof(key), "set.%s", name);
		if (!capture_header_value(header, key, recorded, sizeof(recorded)))
			continue;
		read(context, name, now, sizeof(now));
		if (!capture_setting_same(name, recorded, now, recorded_used, now_used))
		{
			differ++;
			if (report)
				report(context, name, recorded_used, now_used);
		}
	}
	return differ;
}

/* A capture header's "frame_rate=N" line is the frame rate cap the recorded run had requested (frame_rate_requested,
host_gpu_dispatch.c: a profile's cap or display.frame_rate's, as gpu_initialize's GPU_INITIALIZE_FRAME_RATE_SHIFT bits
hold one: 0 the display's pace, 0xffff unlimited). A replay requests the same through host_frame_rate_profile, the call
a profile's cap takes in the game, which decides the same way on both sides whether the cap holds under the display's
rate. */
#define CAPTURE_NO_FRAME_RATE (-2)

/* the recorded cap as host_frame_rate_profile takes one (0 the display's, -1 unlimited, else the cap), or
CAPTURE_NO_FRAME_RATE for a header from before the line */
static inline int capture_recorded_frame_rate(const char *header)
{
	char value[32];
	unsigned recorded;

	if (!capture_header_value(header, "frame_rate", value, sizeof(value)) || sscanf(value, "%u", &recorded) != 1)
		return CAPTURE_NO_FRAME_RATE;
	return recorded == 0xffffu ? -1 : recorded <= 1000 ? (int)recorded : CAPTURE_NO_FRAME_RATE;
}

enum capture_replay_mode { CAPTURE_REPLAY_STEP, CAPTURE_REPLAY_SERIAL, CAPTURE_REPLAY_PACED };

struct capture_replay_pacing
{
	int cap;     /* for host_frame_rate_profile; CAPTURE_NO_FRAME_RATE: none asked */
	double rate; /* paced: frames a second the frames start at */
};

/* A replay's pacing: the frame rate cap (CAP_OVERRIDE: HALO_RENDER_REPLAY_FRAME_RATE, "recorded" or NULL for the
header's, "display", "unlimited" or 1 to 1000) and, paced, the rate frames start at (RATE_OVERRIDE:
HALO_RENDER_REPLAY_RATE; else the cap when there is one under 1001, else 60). A step replay reads every picture back
and asks for no cap. Returns NULL, or why the two cannot be used: a misspelled value, or a paced rate other than a
cap in force (a replay would claim one rate and run at another). */
static inline const char *capture_replay_pacing(const char *header, const char *cap_override, const char *rate_override,
	enum capture_replay_mode mode, struct capture_replay_pacing *out)
{
	out->cap = capture_recorded_frame_rate(header);
	out->rate = 60.0;
	if (cap_override && *cap_override && strcmp(cap_override, "recorded"))
	{
		char *end;
		long value = strtol(cap_override, &end, 10);

		if (!strcmp(cap_override, "display"))
			out->cap = 0;
		else if (!strcmp(cap_override, "unlimited"))
			out->cap = -1;
		else if (!*end && value >= 1 && value <= 1000)
			out->cap = (int)value;
		else
			return "HALO_RENDER_REPLAY_FRAME_RATE is \"recorded\", \"display\", \"unlimited\" or 1 to 1000";
	}
	if (mode == CAPTURE_REPLAY_STEP)
		out->cap = CAPTURE_NO_FRAME_RATE;
	if (mode != CAPTURE_REPLAY_PACED)
		return NULL;
	if (out->cap > 0)
		out->rate = (double)out->cap;
	if (rate_override && *rate_override)
	{
		char *end;
		double value = config_number_parse(rate_override, &end);

		if (*end || value <= 0.0)
			return "HALO_RENDER_REPLAY_RATE is a number of frames a second";
		if (out->cap > 0 && value != (double)out->cap)
			return "HALO_RENDER_REPLAY_RATE differs from the frame rate cap in force (HALO_RENDER_REPLAY_FRAME_RATE)";
		out->rate = value;
	}
	return NULL;
}

/* at a replay's first frame, once the backend is up: the cap asked for, through APPLY (host_frame_rate_profile) */
static inline void capture_frame_rate_apply(int *applied, int cap, void (*apply)(int))
{
	if (*applied || cap == CAPTURE_NO_FRAME_RATE)
		return;
	*applied = 1;
	apply(cap);
}

/* whether a replay waits at a capture's hold records: a serial replay of a fixed-timestep run (the capture's
initialize flags: GPU_INITIALIZE_FIXED_TIMESTEP, however the launch asked for it), whose holds waited on the game's own
vertical blank clock. A real-time run's holds waited on the display, which a replay's present already follows; step
reads every picture back and paced keeps its own rate */
static inline int capture_replay_holds(uint32_t captured_flags, enum capture_replay_mode mode)
{
	return mode == CAPTURE_REPLAY_SERIAL && (captured_flags & GPU_INITIALIZE_FIXED_TIMESTEP) != 0;
}

#endif
