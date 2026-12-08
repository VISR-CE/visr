/*
METAL_COMPILE_LEDGER.H

Every request the Metal backend makes of Metal's compiler, by what the game was doing when it was made. The
target is none during play: a library compiled, a function specialized or a pipeline made while a level or a
menu is on screen is a frame that waits or a draw that is skipped. The ledger is the count that target is
checked against (tools/compile_ledger.py reads its lines; tools/test_metal_compile_calls.py keeps every
request going through it).

A request is counted whether Metal's caches answer it or not: a pipeline read from the binary archive, or a
library the system's cache already holds, is one a device with empty caches compiles. So a run's counts do
not depend on what the machine compiled before, and zero means zero on a first launch after an update.

Phases:

- launch: before the game's first frame context (the backend's own setup).
- load:   a map's list is being warmed (gpu_warm_begin to gpu_warm_end), or the loading screen is up
          (GPU_COMPILE_PROGRESS_BEGIN until GPU_COMPILE_PROGRESS_FIRST_FRAME or _CANCEL).
- menu:   frames of the main menu's own scenario.
- play:   every other frame: a level, its cutscenes, and the menus over it.
- rebuild: a map's kept list is being built again because the formats in force changed (a setting, or a target
          first made after the list was warmed). Each request is logged with the frames of play shown so far:
          with none it is the load going on; with any, the game waited in play, and tools/compile_ledger.py
          fails the run as it does for a request in play.

Under display.async_shaders a list's compiles run on workers after gpu_warm_end returns; the loading screen
waits for them. Where no screen waits (a level started from the console) they land in play and are counted
there, as the draws they delay are play's.

Plain C, for port/ios/tests/compile_ledger_probe.c.
*/
#ifndef METAL_COMPILE_LEDGER_H
#define METAL_COMPILE_LEDGER_H

#include <pthread.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

enum
{
	METAL_LEDGER_LIBRARY,          /* newLibraryWithSource */
	METAL_LEDGER_FUNCTION,         /* newFunctionWithName:constantValues: (a specialization) */
	METAL_LEDGER_RENDER_PIPELINE,  /* newRenderPipelineState */
	METAL_LEDGER_COMPUTE_PIPELINE, /* newComputePipelineState */
	METAL_LEDGER_KINDS
};

enum
{
	METAL_LEDGER_LAUNCH,
	METAL_LEDGER_LOAD,
	METAL_LEDGER_MENU,
	METAL_LEDGER_PLAY,
	METAL_LEDGER_REBUILD,
	METAL_LEDGER_PHASES
};

/* the loading screen's steps (gpu.h's GPU_COMPILE_PROGRESS_* without the header) */
enum
{
	METAL_LEDGER_SCREEN_BEGIN,
	METAL_LEDGER_SCREEN_FIRST_FRAME,
	METAL_LEDGER_SCREEN_CANCEL
};

#define METAL_LEDGER_CLASSES 48
#define METAL_LEDGER_LEVEL 32
#define METAL_LEDGER_EVENTS 512
#define METAL_LEDGER_LATE_EVENTS 64
/* a summary is due after this many frames of a phase without one */
#define METAL_LEDGER_SUMMARY_FRAMES 600

/* one requester (a static string: "game-pipeline", "ssao", ...) */
struct metal_ledger_row
{
	const char *name;
	unsigned long count[METAL_LEDGER_PHASES][METAL_LEDGER_KINDS];
	double seconds[METAL_LEDGER_PHASES][METAL_LEDGER_KINDS];
};

struct metal_compile_ledger
{
	pthread_mutex_t lock;
	int warming, rebuilding, screen, context, menu;
	/* a frame has been presented since the launch: until one has, a request is the launch's, whatever context the
	first frame's work was given before it made the backend's own pipelines */
	int presented;
	char level[METAL_LEDGER_LEVEL];
	/* since the launch */
	struct metal_ledger_row rows[METAL_LEDGER_CLASSES];
	size_t row_count;
	unsigned long dropped;
	/* since the level in LEVEL became the context's: what a summary reports */
	unsigned long level_count[METAL_LEDGER_PHASES][METAL_LEDGER_KINDS];
	unsigned long level_frames[METAL_LEDGER_PHASES];
	unsigned long frames_since_summary;
	/* the rebuild requests made after a frame of the level's menu or play was shown: a wait the player saw. Counted
	here, and printed in the play summary, because the event lines are capped */
	unsigned long level_late_rebuilds;
	/* event lines given out since the launch: METAL_LEDGER_EVENTS at most, and METAL_LEDGER_LATE_EVENTS more for
	late rebuilds, so a launch's early events cannot use up the lines that name a late one */
	unsigned long events, late_events;
};

#define METAL_COMPILE_LEDGER_INITIALIZER { .lock = PTHREAD_MUTEX_INITIALIZER }

static inline const char *metal_ledger_kind_name(int kind)
{
	static const char *const names[METAL_LEDGER_KINDS] = { "library", "function", "render-pipeline", "compute-pipeline" };

	return kind >= 0 && kind < METAL_LEDGER_KINDS ? names[kind] : "?";
}

static inline const char *metal_ledger_phase_name(int phase)
{
	static const char *const names[METAL_LEDGER_PHASES] = { "launch", "load", "menu", "play", "rebuild" };

	return phase >= 0 && phase < METAL_LEDGER_PHASES ? names[phase] : "?";
}

/* (the lock held) */
static inline int metal_ledger_phase_locked(const struct metal_compile_ledger *ledger)
{
	if (ledger->screen)
		return METAL_LEDGER_LOAD;
	if (ledger->rebuilding)
		return METAL_LEDGER_REBUILD;
	if (ledger->warming)
		return METAL_LEDGER_LOAD;
	if (!ledger->context || !ledger->presented)
		return METAL_LEDGER_LAUNCH;
	return ledger->menu ? METAL_LEDGER_MENU : METAL_LEDGER_PLAY;
}

static inline int metal_ledger_phase(struct metal_compile_ledger *ledger)
{
	int phase;

	pthread_mutex_lock(&ledger->lock);
	phase = metal_ledger_phase_locked(ledger);
	pthread_mutex_unlock(&ledger->lock);
	return phase;
}

/* a map's list is being warmed, or no longer */
static inline void metal_ledger_warming(struct metal_compile_ledger *ledger, int on)
{
	pthread_mutex_lock(&ledger->lock);
	ledger->warming = on != 0;
	pthread_mutex_unlock(&ledger->lock);
}

/* a kept list is being built again for other formats (gpu_metal.m, warm_formats_check), or no longer */
static inline void metal_ledger_rebuilding(struct metal_compile_ledger *ledger, int on)
{
	pthread_mutex_lock(&ledger->lock);
	ledger->rebuilding = on != 0;
	pthread_mutex_unlock(&ledger->lock);
}

static inline void metal_ledger_screen(struct metal_compile_ledger *ledger, int step)
{
	pthread_mutex_lock(&ledger->lock);
	ledger->screen = step == METAL_LEDGER_SCREEN_BEGIN;
	pthread_mutex_unlock(&ledger->lock);
}

/* the level's summary line into TEXT (the lock held); returns its length */
static inline size_t metal_ledger_summary_locked(const struct metal_compile_ledger *ledger, int phase, char *text,
	size_t size)
{
	int written = snprintf(text, size, "compile ledger: summary level=%s phase=%s frames=%lu library=%lu function=%lu "
		"render-pipeline=%lu compute-pipeline=%lu", ledger->level[0] ? ledger->level : "none",
		metal_ledger_phase_name(phase), ledger->level_frames[phase],
		ledger->level_count[phase][METAL_LEDGER_LIBRARY], ledger->level_count[phase][METAL_LEDGER_FUNCTION],
		ledger->level_count[phase][METAL_LEDGER_RENDER_PIPELINE], ledger->level_count[phase][METAL_LEDGER_COMPUTE_PIPELINE]);

	/* (the menu's and play's lines also say the level's late rebuilds, one count for the level: a level with menu
	frames only, the main menu, has no play summary to carry it) */
	if ((phase == METAL_LEDGER_MENU || phase == METAL_LEDGER_PLAY) && written > 0 && (size_t)written < size)
		written += snprintf(text + written, size - (size_t)written, " late-rebuild=%lu", ledger->level_late_rebuilds);
	return written < 0 ? 0 : (size_t)written < size ? (size_t)written : size - 1;
}

/* The frame context (gpu_frame_context): the main menu's scenario or not, and the level. A new level ends the
old one's counts: its menu and play summaries go to TEXT (two lines at most, each ended by a newline; empty when
it had no frames) before the counts start again. Returns the text's length. */
static inline size_t metal_ledger_context(struct metal_compile_ledger *ledger, int menu, const char *level, char *text,
	size_t size)
{
	size_t length = 0;
	int phase;

	if (size)
		text[0] = 0;
	pthread_mutex_lock(&ledger->lock);
	if (ledger->context && strncmp(ledger->level, level ? level : "", sizeof(ledger->level) - 1))
	{
		for (phase = METAL_LEDGER_MENU; phase <= METAL_LEDGER_PLAY; phase++)
		{
			if (!ledger->level_frames[phase] || length + 2 >= size)
				continue;
			length += metal_ledger_summary_locked(ledger, phase, text + length, size - length - 1);
			text[length++] = '\n';
			text[length] = 0;
		}
		memset(ledger->level_count, 0, sizeof(ledger->level_count));
		memset(ledger->level_frames, 0, sizeof(ledger->level_frames));
		ledger->level_late_rebuilds = 0;
		ledger->frames_since_summary = 0;
	}
	ledger->context = 1;
	ledger->menu = menu != 0;
	snprintf(ledger->level, sizeof(ledger->level), "%s", level ? level : "");
	pthread_mutex_unlock(&ledger->lock);
	return length;
}

/* A frame was presented. Returns 1, with the phase's summary in TEXT, every METAL_LEDGER_SUMMARY_FRAMES frames
of menu or play, so a run that is ended from outside has logged how far its count reached. */
static inline int metal_ledger_frame(struct metal_compile_ledger *ledger, char *text, size_t size)
{
	int phase, due = 0;

	pthread_mutex_lock(&ledger->lock);
	ledger->presented = 1;
	phase = metal_ledger_phase_locked(ledger);
	ledger->level_frames[phase]++;
	if ((phase == METAL_LEDGER_MENU || phase == METAL_LEDGER_PLAY) &&
		++ledger->frames_since_summary >= METAL_LEDGER_SUMMARY_FRAMES)
	{
		ledger->frames_since_summary = 0;
		metal_ledger_summary_locked(ledger, phase, text, size);
		due = 1;
	}
	pthread_mutex_unlock(&ledger->lock);
	return due;
}

/* One request of KIND by the requester NAME (a static string), which took SECONDS. Returns the phase it is
counted in; in menu, play or a rebuild, TEXT gets its event line while the launch has lines left (METAL_LEDGER_EVENTS). A requester past the table's room is counted under
"other". */
static inline int metal_ledger_note_as(struct metal_compile_ledger *ledger, int as, int kind, const char *name,
	double seconds, char *text, size_t size);

static inline int metal_ledger_note(struct metal_compile_ledger *ledger, int kind, const char *name, double seconds,
	char *text, size_t size)
{
	return metal_ledger_note_as(ledger, -1, kind, name, seconds, text, size);
}

/* The same, counted in the phase AS whatever the game is showing when it ends (-1: the game's own phase). For work
the launch started on a worker that no frame waits for (a presenter's pipelines, presenter_prepare.h): it is the
launch's when it ends a moment into the menu, as it is when it ends before. */
static inline int metal_ledger_note_as(struct metal_compile_ledger *ledger, int as, int kind, const char *name,
	double seconds, char *text, size_t size)
{
	struct metal_ledger_row *row = NULL;
	size_t index;
	int phase;

	if (size)
		text[0] = 0;
	if (kind < 0 || kind >= METAL_LEDGER_KINDS)
		return -1;
	pthread_mutex_lock(&ledger->lock);
	phase = as >= 0 && as < METAL_LEDGER_PHASES ? as : metal_ledger_phase_locked(ledger);
	for (index = 0; index < ledger->row_count && !row; index++)
	{
		if (ledger->rows[index].name == name || !strcmp(ledger->rows[index].name, name))
			row = &ledger->rows[index];
	}
	if (!row && ledger->row_count < METAL_LEDGER_CLASSES)
	{
		row = &ledger->rows[ledger->row_count++];
		memset(row, 0, sizeof(*row));
		row->name = ledger->row_count == METAL_LEDGER_CLASSES ? "other" : name;
	}
	if (!row)
	{
		row = &ledger->rows[METAL_LEDGER_CLASSES - 1];
		ledger->dropped++;
	}
	row->count[phase][kind]++;
	row->seconds[phase][kind] += seconds;
	ledger->level_count[phase][kind]++;
	/* (a rebuild's event says how many frames of the level, its menu's or play's, had been shown: none is a load
	that went on, any is a wait the player saw) */
	if (phase == METAL_LEDGER_MENU || phase == METAL_LEDGER_PLAY || phase == METAL_LEDGER_REBUILD)
	{
		unsigned long shown = phase == METAL_LEDGER_REBUILD ?
			ledger->level_frames[METAL_LEDGER_MENU] + ledger->level_frames[METAL_LEDGER_PLAY] : ledger->level_frames[phase];
		int late = phase == METAL_LEDGER_REBUILD && shown > 0;

		ledger->level_late_rebuilds += late != 0;
		if (late ? ledger->late_events++ < METAL_LEDGER_LATE_EVENTS : ledger->events++ < METAL_LEDGER_EVENTS)
			snprintf(text, size, "compile ledger: event level=%s phase=%s kind=%s class=%s ms=%.2f frame=%lu",
				ledger->level[0] ? ledger->level : "none", metal_ledger_phase_name(phase), metal_ledger_kind_name(kind),
				row->name, seconds * 1e3, shown);
	}
	pthread_mutex_unlock(&ledger->lock);
	return phase;
}

/* the launch's requests of one phase, all requesters and kinds */
static inline unsigned long metal_ledger_total(struct metal_compile_ledger *ledger, int phase)
{
	unsigned long total = 0;
	size_t index;
	int kind;

	pthread_mutex_lock(&ledger->lock);
	for (index = 0; index < ledger->row_count; index++)
		for (kind = 0; kind < METAL_LEDGER_KINDS; kind++)
			total += ledger->rows[index].count[phase][kind];
	pthread_mutex_unlock(&ledger->lock);
	return total;
}

/* The launch's table, a line for each requester and phase that has requests ("compile ledger: class=NAME
phase=PHASE library=N/MS ..."), into TEXT. Returns its length. */
static inline size_t metal_ledger_table(struct metal_compile_ledger *ledger, char *text, size_t size)
{
	size_t length = 0, index;
	int phase, kind;

	if (size)
		text[0] = 0;
	pthread_mutex_lock(&ledger->lock);
	for (index = 0; index < ledger->row_count; index++)
	{
		const struct metal_ledger_row *row = &ledger->rows[index];

		for (phase = 0; phase < METAL_LEDGER_PHASES; phase++)
		{
			unsigned long any = 0;
			int written;

			for (kind = 0; kind < METAL_LEDGER_KINDS; kind++)
				any += row->count[phase][kind];
			if (!any || length + 1 >= size)
				continue;
			written = snprintf(text + length, size - length, "compile ledger: class=%s phase=%s library=%lu/%.1f "
				"function=%lu/%.1f render-pipeline=%lu/%.1f compute-pipeline=%lu/%.1f\n", row->name,
				metal_ledger_phase_name(phase),
				row->count[phase][METAL_LEDGER_LIBRARY], row->seconds[phase][METAL_LEDGER_LIBRARY] * 1e3,
				row->count[phase][METAL_LEDGER_FUNCTION], row->seconds[phase][METAL_LEDGER_FUNCTION] * 1e3,
				row->count[phase][METAL_LEDGER_RENDER_PIPELINE], row->seconds[phase][METAL_LEDGER_RENDER_PIPELINE] * 1e3,
				row->count[phase][METAL_LEDGER_COMPUTE_PIPELINE], row->seconds[phase][METAL_LEDGER_COMPUTE_PIPELINE] * 1e3);
			if (written < 0 || (size_t)written >= size - length)
			{
				text[length] = 0;
				break;
			}
			length += (size_t)written;
		}
	}
	pthread_mutex_unlock(&ledger->lock);
	return length;
}

#endif
