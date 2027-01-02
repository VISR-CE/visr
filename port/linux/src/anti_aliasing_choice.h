/* anti_aliasing_choice.h: which antialiasing runs, from what was asked for, the device's own choice and what the GPU can
do. The one copy of the rule: the renderer (d3d8_device.c) draws the answer, and the log, the benchmark suite's
renderer_state and the performance report name it (halo_anti_aliasing_effective). Plain C and no state, so
port/ios/tests/anti_aliasing_choice_probe.c runs it for every GPU family. */

#ifndef ANTI_ALIASING_CHOICE_H
#define ANTI_ALIASING_CHOICE_H

#include <stdint.h>
#include <string.h>

enum
{
	_anti_aliasing_off,
	_anti_aliasing_fxaa,
	_anti_aliasing_smaa,
	/* "msaa2x", "msaa4x" or "msaa8x": the mono back buffer, its depth buffer
	and whatever is drawn with them multisampled (draw_targets) */
	_anti_aliasing_msaa,
};

/* (samples: multisampling's samples a pixel, 0 for the other methods) */
struct anti_aliasing_choice
{
	int method;
	uint32_t samples;
};

/* display.anti_aliasing's values, the names the reports use too */
static const struct
{
	const char *name;
	struct anti_aliasing_choice choice;
} anti_aliasing_names[] =
{
	{ "off", { _anti_aliasing_off, 0 } },
	{ "fxaa", { _anti_aliasing_fxaa, 0 } },
	{ "smaa", { _anti_aliasing_smaa, 0 } },
	{ "msaa2x", { _anti_aliasing_msaa, 2 } },
	{ "msaa4x", { _anti_aliasing_msaa, 4 } },
	{ "msaa8x", { _anti_aliasing_msaa, 8 } },
};

#define ANTI_ALIASING_NAME_COUNT (sizeof(anti_aliasing_names) / sizeof(anti_aliasing_names[0]))

/* the choice a setting's text names; off for one this build does not have */
static inline struct anti_aliasing_choice anti_aliasing_named(const char *text)
{
	unsigned long index;

	for (index = 0; index < ANTI_ALIASING_NAME_COUNT; index++)
		if (!strcmp(text, anti_aliasing_names[index].name))
			return anti_aliasing_names[index].choice;
	return anti_aliasing_names[0].choice;
}

static inline const char *anti_aliasing_name(struct anti_aliasing_choice choice)
{
	unsigned long index;

	for (index = 0; index < ANTI_ALIASING_NAME_COUNT; index++)
		if (choice.method == anti_aliasing_names[index].choice.method &&
			choice.samples == anti_aliasing_names[index].choice.samples)
			return anti_aliasing_names[index].name;
	return anti_aliasing_names[0].name;
}

/* What runs. asked: the setting in force. device_choice: the value the device's own profile gives, or NULL when it says
nothing. most_samples: the GPU's (gpu_capabilities.max_samples, 1 without multisampling). failed: a bit (1 << method)
for each pass whose programs could not be made.

Anything but off runs as asked or as the nearest thing the device should run:
- multisampling with too many samples takes the most the GPU has;
- multisampling on a GPU without it, and SMAA that cannot be made, take the profile's choice, whose cost was measured
  there: its pass, or off, because a profile that turns antialiasing off found that the device cannot afford one;
- where the profile says nothing, or its choice cannot run either, they take FXAA, the cheapest pass. That holds in stereo
  too: on Vision Pro FXAA runs once for each eye, and on the device it drew both eyes for about SMAA's cost;
- FXAA that cannot be made is off. */
static inline struct anti_aliasing_choice anti_aliasing_choose(const char *asked, const char *device_choice,
	uint32_t most_samples, unsigned int failed)
{
	struct anti_aliasing_choice choice = anti_aliasing_named(asked);

	if (choice.method == _anti_aliasing_msaa && most_samples >= 2)
	{
		if (choice.samples > most_samples)
			choice.samples = most_samples;
		return choice;
	}
	if (choice.method == _anti_aliasing_msaa ||
		(choice.method == _anti_aliasing_smaa && failed & 1u << _anti_aliasing_smaa))
	{
		choice = anti_aliasing_named(device_choice ? device_choice : "fxaa");
		if (choice.method == _anti_aliasing_msaa ||
			(choice.method == _anti_aliasing_smaa && failed & 1u << _anti_aliasing_smaa))
			choice = anti_aliasing_named("fxaa");
	}
	if (choice.method == _anti_aliasing_fxaa && failed & 1u << _anti_aliasing_fxaa)
		choice = anti_aliasing_named("off");
	return choice;
}

#endif
