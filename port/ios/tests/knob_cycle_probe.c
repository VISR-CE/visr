#include "knob_cycle.h"
#include <assert.h>

static void current(const struct knob *knob, char *text, unsigned long size)
{
	if (!strcmp(knob->name, "display.shadow_map_size"))
		snprintf(text, size, "512");
	else if (!strcmp(knob->name, "display.render_height"))
		snprintf(text, size, "700");
	else if (!strcmp(knob->name, "display.effect_resolution"))
		snprintf(text, size, "half");
	else
		snprintf(text, size, "%s", knob->values[0]);
}

/* a setting at a value no narrowed list of display.frame_repeat holds */
static void current_outside(const struct knob *knob, char *text, unsigned long size)
{
	snprintf(text, size, "%s", strcmp(knob->name, "display.frame_repeat") ? knob->values[0] : "2");
}

static int find(const char *name)
{
	for (int index = 0; index < KNOB_COUNT; index++)
		if (!strcmp(knob_table[index].name, name))
			return index;
	return -1;
}

int main(void)
{
	struct knob_state state;
	char label[96];
	const char *name = NULL, *value = NULL;
	int shadow = find("display.shadow_map_size");

	knob_state_reset(&state);
	/* the table itself, whatever its length: each knob a distinct setting with at least two values, none empty
	(a count written here broke every time a knob was added) */
	assert(KNOB_COUNT >= 2 && shadow >= 0);
	for (int index = 0; index < KNOB_COUNT; index++)
	{
		assert(knob_table[index].count >= 2 && find(knob_table[index].name) == index);
		for (int value = 0; value < knob_table[index].count; value++)
			assert(knob_table[index].values[value] && *knob_table[index].values[value]);
	}
	/* choosing a knob shows it at the setting's value and changes nothing */
	assert(!knob_cycle_press(&state, shadow, 0, current, label, sizeof(label), &name, &value));
	assert(!strcmp(label, "shadow map 512") && state.selected == shadow);
	/* left steps down, right up */
	assert(knob_cycle_press(&state, 0, -1, current, label, sizeof(label), &name, &value));
	assert(!strcmp(name, "display.shadow_map_size") && !strcmp(value, "256") && !strcmp(label, "shadow map 256"));
	assert(knob_cycle_press(&state, 0, 1, current, label, sizeof(label), &name, &value) && !strcmp(value, "512"));
	/* the end stops: the label stays, nothing is applied */
	assert(!knob_cycle_press(&state, 0, 1, current, label, sizeof(label), &name, &value));
	assert(!strcmp(label, "shadow map 512"));
	/* the selection wraps both ways; knobs keep their own value */
	assert(!knob_cycle_press(&state, -(shadow + 1), 0, current, label, sizeof(label), &name, &value));
	assert(state.selected == KNOB_COUNT - 1);
	assert(!knob_cycle_press(&state, 1, 0, current, label, sizeof(label), &name, &value) && state.selected == 0);
	/* a number between the values takes the nearest, and a name its own */
	assert(!strcmp(label, "render lines 720"));
	state.selected = find("display.effect_resolution") - 1;
	assert(!knob_cycle_press(&state, 1, 0, current, label, sizeof(label), &name, &value));
	assert(!strcmp(label, "effect resolution half"));
	assert(knob_cycle_press(&state, 0, -1, current, label, sizeof(label), &name, &value) && !strcmp(value, "xbox"));
	state.selected = shadow;
	assert(!knob_cycle_press(&state, 0, 0, current, label, sizeof(label), &name, &value));
	assert(!strcmp(label, "shadow map 512"));
	int aa = find("display.anti_aliasing"), quality = find("display.render_quality");
	assert(aa >= 0 && knob_table[aa].count == 3 && quality >= 0);
	assert(!strcmp(knob_table[aa].values[2], "smaa") && !strcmp(knob_table[aa].shown[2], "SMAA"));
	assert(knob_value_find(&knob_table[quality], "0.60") == 1);
	assert(knob_value_find(&knob_table[quality], "0.68") == 2);
	/* the graphics mode, lowest first */
	int graphics = find("display.graphics");
	assert(graphics >= 0 && knob_table[graphics].count == 3);
	assert(!strcmp(knob_table[graphics].values[0], "hardcore") && !strcmp(knob_table[graphics].values[2], "enhanced"));
	/* the headset's cadence: repeat counts 0, 1, 2 shown as letters; a session starts the chord on it */
	int cadence = find("display.frame_repeat");
	/* (later knobs come after it) */
	assert(cadence == graphics + 1 && knob_table[cadence].count == 3 && knob_table[cadence].kind == KNOB_INTEGER);
	assert(!strcmp(knob_table[cadence].values[1], "1") && !strcmp(knob_table[cadence].shown[1], "B"));
	assert(knob_find("display.frame_repeat") == cadence && knob_find("nope") == -1 && knob_find(NULL) == -1);
	assert(knob_state_start(&state, "display.frame_repeat", ""));
	assert(state.selected == cadence && state.value[cadence] == -1);
	assert(knob_cycle_press(&state, 0, 1, current, label, sizeof(label), &name, &value));
	assert(!strcmp(name, "display.frame_repeat") && !strcmp(value, "1") && !strcmp(label, "cadence B"));
	assert(knob_state_start(&state, "", NULL));
	assert(state.selected == 0);
	/* narrowed to two values in the order given: the letters go by position, C is out of reach, the end stops */
	assert(knob_state_start(&state, "display.frame_repeat", "1,0"));
	assert(knob_cycle_press(&state, 0, 1, current, label, sizeof(label), &name, &value) && !strcmp(label, "cadence B"));
	assert(knob_cycle_press(&state, 0, -1, current, label, sizeof(label), &name, &value) && !strcmp(value, "1"));
	assert(!strcmp(label, "cadence A") && !knob_cycle_press(&state, 0, -1, current, label, sizeof(label), &name, &value));
	assert(knob_cycle_press(&state, 0, 1, current, label, sizeof(label), &name, &value) && !strcmp(value, "0"));
	assert(!knob_cycle_press(&state, 0, 1, current, label, sizeof(label), &name, &value) && !strcmp(label, "cadence B"));
	/* a narrowed knob first touched at a value outside its list applies its first value, so the letter is in force,
	whichever way the press went */
	for (int delta = -1; delta <= 1; delta++)
	{
		name = value = NULL;
		assert(knob_state_start(&state, "display.frame_repeat", "1,0"));
		assert(knob_cycle_press(&state, 0, delta, current_outside, label, sizeof(label), &name, &value));
		assert(!strcmp(name, "display.frame_repeat") && !strcmp(value, "1") && !strcmp(label, "cadence A"));
		assert(knob_cycle_press(&state, 0, 1, current_outside, label, sizeof(label), &name, &value) && !strcmp(value, "0"));
	}
	assert(knob_state_start(&state, "display.frame_repeat", "1,0"));
	/* the other knobs stay whole (the next knob after the cadence, wherever the table puts it) */
	assert(!knob_cycle_press(&state, 1, 0, current, label, sizeof(label), &name, &value)
		&& state.selected == (cadence + 1) % KNOB_COUNT);
	assert(knob_at(&state, cadence)->count == 2 && knob_at(&state, 0) == &knob_table[0]);
	/* a list that is not two or more of the knob's own values leaves it whole */
	const char *bad[] = { "1", "1,1", "0,9", "0,1,", ",0", "0, 1", "0,1,2,0" };
	for (unsigned int index = 0; index < sizeof(bad) / sizeof(*bad); index++)
	{
		assert(!knob_state_start(&state, "display.frame_repeat", bad[index]));
		assert(state.selected == cadence && knob_at(&state, cadence)->count == 3);
	}
	assert(!knob_state_start(&state, "", "0,1"));
	puts("PASS: knob cycle selects, steps, stops at the ends and wraps");
	return 0;
}
