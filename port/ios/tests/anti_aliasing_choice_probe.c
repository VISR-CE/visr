/* What display.anti_aliasing really runs on each GPU family, through the renderer's own functions.

The gate (metal_gate.h) resolves every Apple family the app can meet and a Mac, its multisampling answer becomes the
front end's max_samples as gpu_metal.m makes it, and anti_aliasing_read, anti_aliasing_prepare and
halo_anti_aliasing_effective, taken from d3d8_device.c by tools/test_anti_aliasing_choice.py
(anti_aliasing_functions.inc), decide and name the antialiasing. Only making a pass's programs is stubbed. */
#include "anti_aliasing_choice.h"
#include "metal_gate.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int BOOL;
#define FALSE 0
#define TRUE 1

static struct metal_gate probe_gate;

/* fake: the gate of the family under test */
const struct metal_gate *metal_gate(void)
{
	return &probe_gate;
}

/* fake: resolves the family under test with the real rule */
void metal_gate_adopt_facts(const struct metal_gate_facts *facts)
{
	metal_gate_resolve(facts, &probe_gate);
}

/* the front end's state and the settings the functions read */
static struct { BOOL gl_ready; } device;
static struct { uint8_t max_samples; } device_capabilities;
static int anti_aliasing_method = -1;
static char anti_aliasing_live_text[32], anti_aliasing_asked[32];
static BOOL anti_aliasing_ready;
static uint32_t anti_aliasing_samples;
static unsigned int anti_aliasing_failed;
static unsigned long anti_aliasing_pass_count;

/* the profile's value, NULL when it says nothing */
static const char *stored, *profile;
/* the passes (1 << method) whose programs cannot be made */
static unsigned int broken;
static char logged[1024];

static int halo_scene_class(void)
{
	return 0;
}

/* fake: the stored setting under test */
static void config_scene_string(const char *name, int scene, char *text, size_t size)
{
	(void)name;
	(void)scene;
	snprintf(text, size, "%s", stored);
}

/* fake: the profile value under test, or the setting's own default */
static int config_default(const char *name, char *text, size_t size)
{
	(void)name;
	snprintf(text, size, "%s", profile ? profile : "off");
	return 1;
}

/* fake: whether the profile under test gives a value */
int config_profile_sets(const char *name)
{
	(void)name;
	return profile != NULL;
}

/* fake: captures log lines the probe reads back */
static void platform_log(const char *format, ...)
{
	unsigned long length = strlen(logged);
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(logged + length, sizeof(logged) - length, format, arguments);
	va_end(arguments);
}

static BOOL anti_aliasing_make(int method)
{
	return !(broken & 1u << method);
}

static void anti_aliasing_prepare(void);
static BOOL anti_aliasing_fallback_changed(void);

#include "anti_aliasing_functions.inc"

static int failures;

static void expect(const char *gpu, const char *expected)
{
	const char *drawn = halo_anti_aliasing_effective();
	struct anti_aliasing_choice choice = anti_aliasing_named(expected);
	/* what the renderer draws with is what it says it draws */
	int wired = anti_aliasing_method == choice.method && anti_aliasing_samples == choice.samples &&
		anti_aliasing_ready == (choice.method == _anti_aliasing_fxaa || choice.method == _anti_aliasing_smaa);

	if (strcmp(drawn, expected) || !wired)
	{
		fprintf(stderr, "%s: \"%s\" with a profile of \"%s\" runs %s (method %d, %u samples, ready %d), not %s\n", gpu,
			stored, profile ? profile : "(nothing)", drawn, anti_aliasing_method, (unsigned)anti_aliasing_samples,
			anti_aliasing_ready, expected);
		failures++;
	}
}

static void choose(const char *setting, const char *device_choice)
{
	stored = setting;
	profile = device_choice;
	anti_aliasing_method = -1;
	logged[0] = 0;
	anti_aliasing_read();
}

/* the profile changes while the game runs; what is drawn follows it at the next read and then stays put */
static void update(const char *gpu, const char *device_choice, const char *expected)
{
	profile = device_choice;
	anti_aliasing_read();
	expect(gpu, expected);
	logged[0] = 0;
	anti_aliasing_read();
	if (logged[0])
	{
		fprintf(stderr, "%s: a read with nothing changed chose again: %s\n", gpu, logged);
		failures++;
	}
}

/* most: the samples the GPU's textures take, before the gate */
static void gpu(int family, int mac, uint8_t most)
{
	static const char *const asked[] = { "off", "fxaa", "smaa", "msaa2x", "msaa4x", "msaa8x" };
	static const char *const profiles[] = { NULL, "off", "fxaa", "smaa", "msaa4x" };
	/* what each of those profiles falls back to */
	static const char *const fallbacks[] = { "fxaa", "off", "fxaa", "smaa", "fxaa" };
	struct metal_gate_facts facts = { 0 };
	int multisampling = family >= 5 || mac;
	char name[32];
	unsigned long index, other;

	snprintf(name, sizeof(name), mac ? "Mac (Apple%d)" : "Apple%d", family);
	for (index = 1; index <= (unsigned long)family; index++)
		facts.apple_families |= UINT32_C(1) << index;
	facts.mac = (uint8_t)mac;
	metal_gate_adopt_facts(&facts);
	device_capabilities.max_samples = metal_pass(METAL_PASS_MSAA) ? most : 1;
	for (index = 0; index < sizeof(asked) / sizeof(asked[0]); index++)
		for (other = 0; other < sizeof(profiles) / sizeof(profiles[0]); other++)
		{
			const char *expected = asked[index];

			if (index >= 3)
			{
				if (!multisampling)
					expected = fallbacks[other];
				else if (index == 5 && most == 4)
					expected = "msaa4x";
			}
			choose(asked[index], profiles[other]);
			expect(name, expected);
			/* the log says so exactly where something else runs */
			if (!strstr(logged, "cannot run") != !strcmp(expected, asked[index]))
			{
				fprintf(stderr, "%s: \"%s\" runs %s and the log is: %s\n", name, asked[index], expected, logged);
				failures++;
			}
			if (strcmp(anti_aliasing_asked, asked[index]))
			{
				fprintf(stderr, "%s: the setting asked for, %s, became %s\n", name, asked[index], anti_aliasing_asked);
				failures++;
			}
		}
	/* a profile update changes what stands in, and nothing that runs as asked */
	for (index = 0; index < sizeof(asked) / sizeof(asked[0]); index++)
	{
		choose(asked[index], NULL);
		for (other = 0; other < sizeof(profiles) / sizeof(profiles[0]); other++)
			update(name, profiles[other], index < 3 ? asked[index] : !multisampling ? fallbacks[other] :
				index == 5 && most == 4 ? "msaa4x" : asked[index]);
	}
	/* a value this build does not have stays off */
	choose("txaa", "smaa");
	expect(name, "off");
	/* a pass that cannot be made hands over to the next one */
	broken = 1u << _anti_aliasing_smaa;
	for (other = 0; other < sizeof(profiles) / sizeof(profiles[0]); other++)
	{
		choose("smaa", profiles[other]);
		expect(name, other == 1 ? "off" : "fxaa");
	}
	choose("smaa", NULL);
	update(name, "off", "off");
	update(name, "fxaa", "fxaa");
	update(name, "smaa", "fxaa");
	choose("msaa4x", "smaa");
	expect(name, multisampling ? "msaa4x" : "fxaa");
	broken |= 1u << _anti_aliasing_fxaa;
	choose("smaa", NULL);
	expect(name, "off");
	/* and is tried again the next time it is asked for */
	broken = 0;
	choose("smaa", "off");
	expect(name, "smaa");
}

/* arguments: values the device profiles that draw in stereo ship. FXAA draws each eye, so it stands in for SMAA there */
int main(int argc, char **argv)
{
	int family;

	/* before the backend is up nothing is drawn; the choice is made once it is */
	stored = "fxaa";
	profile = "off";
	anti_aliasing_read();
	if (strcmp(halo_anti_aliasing_effective(), "off"))
		failures++;
	device.gl_ready = TRUE;
	anti_aliasing_prepare();
	expect("the backend's start", "fxaa");
	for (family = 2; family <= 11; family++)
	{
		gpu(family, 0, 4);
		gpu(family, 0, 8);
	}
	gpu(7, 1, 8);
	gpu(0, 1, 8);
	for (family = 1; family < argc; family++)
	{
		device_capabilities.max_samples = 4;
		broken = 1u << _anti_aliasing_smaa;
		choose(argv[family], argv[family]);
		expect("stereo, SMAA not made", !strcmp(argv[family], "smaa") ? "fxaa" : argv[family]);
		broken = 0;
	}
	if (failures)
		return 1;
	puts("antialiasing: every family runs what was asked for or the nearest it has");
	return 0;
}
