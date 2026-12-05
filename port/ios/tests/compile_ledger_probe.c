/* The compile ledger's phases: a request is counted where the game was when it was made, a level's counts end
with the level, and what is still compiling when frames of a level are shown is play's. */
#include "metal_compile_ledger.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>

static struct metal_compile_ledger ledger = METAL_COMPILE_LEDGER_INITIALIZER;
static char text[4096];

static int note(int kind, const char *name)
{
	return metal_ledger_note(&ledger, kind, name, 0.002, text, sizeof(text));
}

static void frames(unsigned long count)
{
	while (count--)
		(void)metal_ledger_frame(&ledger, text, sizeof(text));
}

static void phases(void)
{
	/* the backend's own setup, before the game says what it draws */
	assert(note(METAL_LEDGER_LIBRARY, "utilities") == METAL_LEDGER_LAUNCH && !text[0]);
	/* the menu's list is warmed, then the menu draws */
	metal_ledger_warming(&ledger, 1);
	assert(note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline") == METAL_LEDGER_LOAD && !text[0]);
	metal_ledger_warming(&ledger, 0);
	assert(metal_ledger_context(&ledger, 1, "ui", text, sizeof(text)) == 0);
	/* the first frame's work has its context before the backend makes its own pipelines for it: still the launch's
	until a frame is presented */
	assert(note(METAL_LEDGER_RENDER_PIPELINE, "utilities") == METAL_LEDGER_LAUNCH && !text[0]);
	frames(10);
	assert(note(METAL_LEDGER_RENDER_PIPELINE, "quad") == METAL_LEDGER_MENU);
	assert(strstr(text, "compile ledger: event level=ui phase=menu kind=render-pipeline class=quad ") && strstr(text, "frame=10"));
	/* a level loads behind the loading screen: its warm-up, and what the workers finish while the screen waits */
	metal_ledger_screen(&ledger, METAL_LEDGER_SCREEN_BEGIN);
	assert(note(METAL_LEDGER_LIBRARY, "game-shader") == METAL_LEDGER_LOAD);
	metal_ledger_warming(&ledger, 1);
	metal_ledger_warming(&ledger, 0);
	assert(note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline") == METAL_LEDGER_LOAD && !text[0]);
	/* the level's context arrives while the screen is still up: the menu's counts close, the phase stays load */
	assert(metal_ledger_context(&ledger, 0, "a10", text, sizeof(text)) > 0);
	assert(strstr(text, "summary level=ui phase=menu frames=10 library=0 function=0 render-pipeline=1 compute-pipeline=0 late-rebuild=0\n"));
	assert(!strstr(text, "phase=play"));
	assert(note(METAL_LEDGER_FUNCTION, "vertex-specialization") == METAL_LEDGER_LOAD);
	metal_ledger_screen(&ledger, METAL_LEDGER_SCREEN_FIRST_FRAME);
	/* play: nothing asked for, and a summary once enough frames have gone by */
	assert(metal_ledger_phase(&ledger) == METAL_LEDGER_PLAY);
	frames(METAL_LEDGER_SUMMARY_FRAMES - 1);
	assert(metal_ledger_frame(&ledger, text, sizeof(text)) == 1);
	assert(!strcmp(text, "compile ledger: summary level=a10 phase=play frames=600 library=0 function=0 render-pipeline=0 "
		"compute-pipeline=0 late-rebuild=0"));
	/* a request in play is an event, and the next summary counts it */
	assert(note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline-hud") == METAL_LEDGER_PLAY);
	assert(strstr(text, "phase=play kind=render-pipeline class=game-pipeline-hud ms=2.00 frame=600"));
	frames(METAL_LEDGER_SUMMARY_FRAMES - 1);
	assert(metal_ledger_frame(&ledger, text, sizeof(text)) == 1 && strstr(text, "frames=1200 library=0 function=0 render-pipeline=1 "));
	/* work the launch started on a worker, which no frame waits for, ending in play: the launch's, without an event,
	and play's count is as it was */
	assert(metal_ledger_note_as(&ledger, METAL_LEDGER_LAUNCH, METAL_LEDGER_LIBRARY, "stereo-presenter", 0.002, text,
		sizeof(text)) == METAL_LEDGER_LAUNCH && !text[0]);
	assert(metal_ledger_total(&ledger, METAL_LEDGER_PLAY) == 1 && metal_ledger_total(&ledger, METAL_LEDGER_MENU) == 1);
	assert(metal_ledger_total(&ledger, METAL_LEDGER_LOAD) == 4 && metal_ledger_total(&ledger, METAL_LEDGER_LAUNCH) == 3);
	/* a kept list built again after frames were shown: its own phase, whatever else is set but the loading screen,
	said with the frames shown (the menu's would count too) and counted in the play summary */
	metal_ledger_rebuilding(&ledger, 1);
	metal_ledger_warming(&ledger, 1);
	assert(note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline") == METAL_LEDGER_REBUILD);
	assert(strstr(text, "phase=rebuild kind=render-pipeline class=game-pipeline ms=2.00 frame=1200"));
	metal_ledger_warming(&ledger, 0);
	metal_ledger_rebuilding(&ledger, 0);
	assert(metal_ledger_total(&ledger, METAL_LEDGER_REBUILD) == 1 && metal_ledger_total(&ledger, METAL_LEDGER_LOAD) == 4);
	frames(METAL_LEDGER_SUMMARY_FRAMES - 1);
	assert(metal_ledger_frame(&ledger, text, sizeof(text)) == 1 && strstr(text, "frames=1800 ") && strstr(text, " late-rebuild=1"));
}

/* a level started without a loading screen (from the console): the list's own compiles are load's, the workers'
later ones play's, and a failed network load takes the screen down without a first frame */
static void without_a_screen(void)
{
	metal_ledger_warming(&ledger, 1);
	assert(note(METAL_LEDGER_LIBRARY, "game-shader") == METAL_LEDGER_LOAD);
	metal_ledger_warming(&ledger, 0);
	assert(metal_ledger_context(&ledger, 0, "bloodgulch", text, sizeof(text)) > 0 && strstr(text, "level=a10 phase=play frames=1800"));
	assert(note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline") == METAL_LEDGER_PLAY && strstr(text, "level=bloodgulch"));
	metal_ledger_screen(&ledger, METAL_LEDGER_SCREEN_BEGIN);
	assert(metal_ledger_phase(&ledger) == METAL_LEDGER_LOAD);
	metal_ledger_screen(&ledger, METAL_LEDGER_SCREEN_CANCEL);
	assert(metal_ledger_phase(&ledger) == METAL_LEDGER_PLAY);
}

static void table(void)
{
	size_t length = metal_ledger_table(&ledger, text, sizeof(text));
	/* (static: the ledger keeps a requester's name by pointer) */
	static char name[METAL_LEDGER_CLASSES + 8][16];
	int index;

	assert(length && strstr(text, "compile ledger: class=game-pipeline-hud phase=play library=0/0.0 function=0/0.0 "
		"render-pipeline=1/2.0 compute-pipeline=0/0.0\n"));
	assert(strstr(text, "class=utilities phase=launch library=1/2.0"));
	/* more requesters than the table holds are counted, under "other" */
	for (index = 0; index < METAL_LEDGER_CLASSES + 8; index++)
	{
		snprintf(name[index], sizeof(name[index]), "requester-%d", index);
		assert(note(METAL_LEDGER_COMPUTE_PIPELINE, name[index]) == METAL_LEDGER_PLAY);
	}
	assert(metal_ledger_total(&ledger, METAL_LEDGER_PLAY) == 2 + METAL_LEDGER_CLASSES + 8);
	assert(ledger.rows[METAL_LEDGER_CLASSES - 1].name && !strcmp(ledger.rows[METAL_LEDGER_CLASSES - 1].name, "other"));
	/* a text too small for the table is cut at a whole line */
	length = metal_ledger_table(&ledger, text, 200);
	assert(length < 200 && (!length || text[length - 1] == '\n'));
	assert(note(99, "nothing") == -1);
}

static void *worker(void *unused)
{
	char line[256];
	int index;

	(void)unused;
	for (index = 0; index < 2000; index++)
		(void)metal_ledger_note(&ledger, index % METAL_LEDGER_KINDS, "worker", 0.0, line, sizeof(line));
	return NULL;
}

/* workers enter requests while the game thread changes phase and counts frames */
static void threads(void)
{
	pthread_t workers[4];
	unsigned long before = 0, after = 0;
	int index, phase;

	for (phase = 0; phase < METAL_LEDGER_PHASES; phase++)
		before += metal_ledger_total(&ledger, phase);
	for (index = 0; index < 4; index++)
		pthread_create(&workers[index], NULL, worker, NULL);
	for (index = 0; index < 2000; index++)
	{
		metal_ledger_warming(&ledger, index & 1);
		(void)metal_ledger_frame(&ledger, text, sizeof(text));
	}
	for (index = 0; index < 4; index++)
		pthread_join(workers[index], NULL);
	for (phase = 0; phase < METAL_LEDGER_PHASES; phase++)
		after += metal_ledger_total(&ledger, phase);
	assert(after - before == 8000);
}

int main(void)
{
	phases();
	without_a_screen();
	table();
	threads();
	puts("compile-ledger-probe: ok");
	return 0;
}
