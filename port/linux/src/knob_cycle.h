#ifndef KNOB_CYCLE_H
#define KNOB_CYCLE_H

/* debug.knob_cycle: the quality settings the chord (xinput_sdl.c) cycles while the game runs, each with the values it
steps through in order (the last is the heaviest) and the text shown for one. The state is the knob chosen and where
each knob stands; the chord's presses come in as a step in the knob chosen (up and down) or in its value (left and
right). Nothing is saved: the next launch takes the settings again. */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define KNOB_VALUE_MAXIMUM 6

enum knob_kind { KNOB_INTEGER, KNOB_BOOLEAN, KNOB_STRING, KNOB_REAL };

struct knob
{
	const char *label;
	const char *name;
	enum knob_kind kind;
	int count;
	const char *values[KNOB_VALUE_MAXIMUM];
	const char *shown[KNOB_VALUE_MAXIMUM];
};

/* The render height does not apply under foveated head-tracked stereo (the Compositor's rate maps size the eyes);
the shadow map and effect targets are allocated again at their new size on first use, and the old ones stay
allocated until the app quits. Not here because they cannot change while the game runs:
display.compressed_textures, display.renderer and display.foveation. (display.upscaled_textures does change live,
xbox_textures.c's texture_upscale_settings_read, and has its own debug.upscaled_textures_toggle.) */
/* probe-region: knob-table */
static const struct knob knob_table[] = {
	/* (no "profile" step: a live set is the player's own choice for this run, which a profile's value never
	replaces again until the app quits) */
	{ "render lines", "display.render_height", KNOB_INTEGER, 4, { "540", "720", "900", "1080" },
		{ "540", "720", "900", "1080" } },
	{ "shadow map", "display.shadow_map_size", KNOB_INTEGER, 3, { "128", "256", "512" },
		{ "128", "256", "512" } },
	{ "anisotropy", "display.anisotropic_filtering", KNOB_INTEGER, 5, { "1", "2", "4", "8", "16" },
		{ "1x", "2x", "4x", "8x", "16x" } },
	{ "model detail", "display.model_lod", KNOB_STRING, 2, { "auto", "max" }, { "auto", "max" } },
	/* (only the choices profiles and --set accept, port_profile_keys.h: the chord's set goes through config_set_live,
	which refuses multisampling there) */
	{ "anti-aliasing", "display.anti_aliasing", KNOB_STRING, 3, { "off", "fxaa", "smaa" }, { "off", "FXAA", "SMAA" } },
	{ "render quality", "display.render_quality", KNOB_REAL, 3, { "0.5", "0.6", "0.7" }, { "0.5", "0.6", "0.7" } },
	{ "effect resolution", "display.effect_resolution", KNOB_STRING, 3, { "xbox", "half", "full" }, { "xbox", "half", "full" } },
	{ "per-pixel lighting", "display.per_pixel_lighting", KNOB_BOOLEAN, 2, { "false", "true" }, { "off", "on" } },
	{ "light highlight", "display.point_light_highlight", KNOB_INTEGER, 5, { "0", "1", "2", "3", "4" },
		{ "off", "1 dim", "2", "3", "4 bright" } },
	{ "point lights", "display.point_light_limit", KNOB_INTEGER, 4, { "2", "4", "6", "8" }, { "2", "4", "6", "8" } },
	/* debug.ssao (spike): off, on, the AO term alone (d3d8_device.c) */
	{ "ambient occlusion", "debug.ssao", KNOB_INTEGER, 3, { "0", "1", "2" }, { "setting", "on", "AO only" } },
	/* display.scene_precision: the scene's targets are made again in the other format from the next frame
	(scene_precision_frame); debug.present_dither: the present pass's dither where the frame has more bits than the
	layer, on or off from the next frame (the Apple TV grain check) */
	{ "scene precision", "display.scene_precision", KNOB_INTEGER, 2, { "8", "16" }, { "8 bits", "16 bits" } },
	{ "present dither", "debug.present_dither", KNOB_STRING, 2, { "off", "auto" }, { "off", "on" } },
	/* HDR light sources (hdr_light.h): display.hdr remakes the scene's targets from the next frame (scene_role_wanted);
	the gain and the lamps change at the next frame (hdr_settings_read), so each can be compared in place. */
	{ "HDR", "display.hdr", KNOB_BOOLEAN, 2, { "false", "true" }, { "off", "on" } },
	{ "HDR gain", "debug.hdr_gain", KNOB_REAL, 2, { "1.0", "1.5" }, { "1.0", "1.5" } },
	{ "HDR lamps", "debug.hdr_lamps", KNOB_BOOLEAN, 2, { "false", "true" }, { "off", "on" } },
	/* (display.graphics: per-frame settings change on the next frame; Hardcore's picture size and rate at the next
	level) */
	{ "graphics", "display.graphics", KNOB_STRING, 3, { "hardcore", "classic", "enhanced" },
		{ "hardcore", "classic", "enhanced" } },
	/* Vision Pro: the Compositor's frame repeat count, set live between frames (host_stereo_frame_repeat_set): a
	frame every refresh (90 Hz, or the uneven cadence when frames run long), every second (steady 45) or every third
	(steady 30). Shown by letter so a comparison does not lead with the rate */
	{ "cadence", "display.frame_repeat", KNOB_INTEGER, 3, { "0", "1", "2" }, { "A", "B", "C" } },
	/* iPhone Duo: each player's view in two-screen play */
	{ "two-screen lines", "debug.two_screens_lines", KNOB_STRING, 3, { "shared", "720", "1080" },
		{ "shared", "720", "1080" } },
	/* split screen's HUD with three or four players on one display: its size against one player's */
	{ "HUD size", "debug.split_hud_scale", KNOB_REAL, 4, { "0.75", "0.65", "0.55", "0.5" },
		{ "75%", "65%", "55%", "50%" } },
	/* iPhone Duo two-screen play's HUD (each view on its own display): its size against one player's */
	{ "two-screen HUD size", "debug.two_screens_hud_scale", KNOB_REAL, 4, { "0.65", "0.75", "0.55", "0.5" },
		{ "65%", "75%", "55%", "50%" } },
	/* a view's HUD about a camera hole in its display (hud_clear.h's rules) */
	{ "HUD hole", "debug.hud_hole_rule", KNOB_STRING, 4, { "side", "in", "down", "each" },
		{ "ammo sideways", "both sides in", "row down", "each alone (old)" } },
};
/* probe-region-end: knob-table */
#define KNOB_COUNT ((int)(sizeof(knob_table) / sizeof(*knob_table)))

struct knob_state
{
	int selected;
	/* each knob's value, -1 until it is first asked for */
	int value[KNOB_COUNT];
	/* debug.knob_cycle_values: the knob with only these values, in this order; narrowed_index -1 without them */
	int narrowed_index;
	struct knob narrowed;
};

/* the knob at an index of the table, as the state narrows it */
static inline const struct knob *knob_at(const struct knob_state *state, int index)
{
	return index == state->narrowed_index ? &state->narrowed : &knob_table[index];
}

static inline void knob_state_reset(struct knob_state *state)
{
	int index;

	state->selected = 0;
	state->narrowed_index = -1;
	for (index = 0; index < KNOB_COUNT; index++)
		state->value[index] = -1;
}

/* the knob for a setting's config name, or -1 */
static inline int knob_find(const char *name)
{
	int index;

	for (index = 0; name && index < KNOB_COUNT; index++)
		if (!strcmp(knob_table[index].name, name))
			return index;
	return -1;
}

/* debug.knob_cycle_start: the chord starts on this setting's knob (a session's comparison needs no up or down
presses); an empty or unknown name starts on the first. values (debug.knob_cycle_values, a comma-separated list)
narrows that knob to two or more of its own values in the order given, shown as A, B, ... by position, so a session
can hide which value a letter is. Returns 0, leaving the knob whole, for a list that is not that */
static inline int knob_state_start(struct knob_state *state, const char *name, const char *values)
{
	int index = knob_find(name);
	static const char *const letters[] = { "A", "B", "C", "D", "E", "F" };
	_Static_assert(sizeof(letters) / sizeof(*letters) >= KNOB_VALUE_MAXIMUM, "a letter for every value");
	struct knob narrowed;

	knob_state_reset(state);
	if (index >= 0)
		state->selected = index;
	if (!values || !*values)
		return 1;
	if (index < 0)
		return 0;
	narrowed = knob_table[index];
	narrowed.count = 0;
	while (*values)
	{
		size_t length = strcspn(values, ",");
		int from, match = -1;

		for (from = 0; from < knob_table[index].count; from++)
			if (strlen(knob_table[index].values[from]) == length && !strncmp(knob_table[index].values[from], values, length))
				match = from;
		if (match < 0)
			return 0;
		for (from = 0; from < narrowed.count; from++)
			if (narrowed.values[from] == knob_table[index].values[match])
				return 0;
		narrowed.values[narrowed.count] = knob_table[index].values[match];
		narrowed.shown[narrowed.count] = letters[narrowed.count];
		narrowed.count++;
		values += length;
		if (*values == ',' && !*++values)
			return 0;
	}
	if (narrowed.count < 2)
		return 0;
	state->narrowed = narrowed;
	state->narrowed_index = index;
	return 1;
}

/* the position of the setting's value text among the knob's values: an exact match, else for numbers the nearest */
static inline int knob_value_find(const struct knob *knob, const char *text)
{
	int index, best = 0;
	double wanted = atof(text), distance = -1;

	for (index = 0; index < knob->count; index++)
		if (!strcmp(knob->values[index], text))
			return index;
	if (knob->kind != KNOB_INTEGER && knob->kind != KNOB_REAL)
		return 0;
	for (index = 0; index < knob->count; index++)
	{
		double gap = atof(knob->values[index]) - wanted;

		if (gap < 0) gap = -gap;

		if (distance < 0 || gap < distance)
		{
			distance = gap;
			best = index;
		}
	}
	return best;
}

/* The chord's press: select_delta moves to the next or previous knob (round the table), value_delta moves the knob
chosen to the next or previous value (stopping at the ends). current(knob, text, size) writes the setting's value as
it stands, for a knob not yet touched. label gets the text to show; the return is 1 when a value changed and
name/value are what to apply, else 0 (a knob only chosen, or already at its end). A narrowed knob's letter must be
the value in force, so a narrowed knob first touched at a value outside its list applies its first value instead of
the press (the whole table's knobs keep the nearest value, which their labels show). */
static inline int knob_cycle_press(struct knob_state *state, int select_delta, int value_delta,
	void (*current)(const struct knob *knob, char *text, unsigned long size), char *label, unsigned long label_size,
	const char **name, const char **value)
{
	const struct knob *knob;
	int changed = 0;

	if (select_delta)
		state->selected = (state->selected + select_delta + KNOB_COUNT) % KNOB_COUNT;
	knob = knob_at(state, state->selected);
	if (state->value[state->selected] < 0)
	{
		char text[64] = "";

		current(knob, text, sizeof(text));
		state->value[state->selected] = knob_value_find(knob, text);
		if (state->selected == state->narrowed_index && strcmp(knob->values[state->value[state->selected]], text))
		{
			state->value[state->selected] = 0;
			*name = knob->name;
			*value = knob->values[0];
			changed = 1;
			value_delta = 0;
		}
	}
	if (value_delta)
	{
		int next = state->value[state->selected] + value_delta;

		if (next >= 0 && next < knob->count)
		{
			state->value[state->selected] = next;
			*name = knob->name;
			*value = knob->values[next];
			changed = 1;
		}
	}
	snprintf(label, label_size, "%s %s", knob->label, knob->shown[state->value[state->selected]]);
	return changed;
}

#endif
