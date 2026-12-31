/* The saved game's writer in the host: see host_save_writer.h and port/runtime/save_writer.h. */
#include "host_save_writer.h"
#include "host.h"
#include "save_writer.h"

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef __APPLE__
#include <TargetConditionals.h>
#endif
#if TARGET_OS_TV
void host_defaults_backup_removing(const char *folder); /* host_defaults_backup.m */
void host_defaults_backup_soon(void);
#endif

static void writer_log(int warning, const char *line)
{
	host_logf(warning ? HOST_LOG_WARN : HOST_LOG_INFO, "%s", line);
}

void host_save_writer_start(const char *save_root)
{
	char session[1100];

	save_writer_start(NULL, writer_log);
	if ((size_t)snprintf(session, sizeof(session), "%s/z", save_root) < sizeof(session))
		save_writer_clean(NULL, session);
}

void host_save_writer_unlinking(const char *path)
{
	const char *name = path ? strrchr(path, '/') : NULL;

	if (name && !strcmp(name + 1, SAVED_GAME_FILE))
		save_writer_withdraw(path);
}

void host_save_withdraw_folder(const char *folder_path)
{
	if (folder_path)
		save_writer_withdraw_folder(folder_path);
}

void host_save_folder_removing(const char *folder_path)
{
#if TARGET_OS_TV
	if (folder_path)
		host_defaults_backup_removing(folder_path);
#else
	(void)folder_path;
#endif
}

void host_save_folder_removed(void)
{
#if TARGET_OS_TV
	host_defaults_backup_soon();
#endif
}

int host_save_checkpoint_failed(void)
{
	return save_writer_failed_count() != 0;
}

/* save_writer_wait, and how long it took */
static int timed_wait(double seconds, double *milliseconds)
{
	struct timespec began, ended;
	int idle;

	clock_gettime(CLOCK_MONOTONIC, &began);
	idle = save_writer_wait(seconds);
	clock_gettime(CLOCK_MONOTONIC, &ended);
	*milliseconds = (double)(ended.tv_sec - began.tv_sec) * 1e3 + (double)(ended.tv_nsec - began.tv_nsec) / 1e6;
	return idle;
}

int host_save_writer_wait(double seconds)
{
	double milliseconds;
	int idle = timed_wait(seconds, &milliseconds);

	if (idle)
		host_logf(HOST_LOG_INFO, "saved game: nothing was being written after %.0f ms", milliseconds);
	else
		host_logf(HOST_LOG_INFO, "saved game: timed out, a save was still being written after %.0f ms; the file stays the "
			"one before it", milliseconds);
	return idle;
}

static void *background_wait_thread(void *context)
{
	double seconds = *(double *)context;
	double milliseconds;
	int idle;

	free(context);
	idle = timed_wait(seconds, &milliseconds);
	/* (the game's thread may still ask for a write before it holds at its next frame; and a wait cut short by
	   the app's suspension ends when the app runs again, which the time shows) */
	if (idle)
		host_logf(HOST_LOG_INFO, "in the background: nothing was being written to a save file after %.0f ms",
			milliseconds);
	else
		host_logf(HOST_LOG_INFO, "in the background: a save file was still being written after %.0f s; the write goes on "
			"while the app runs, and the file is the one before it until then", seconds);
	return NULL;
}

void host_save_writer_wait_in_background(double seconds)
{
	double *context = malloc(sizeof(*context));
	pthread_t thread;

	if (!context)
		return;
	*context = seconds;
	if (pthread_create(&thread, NULL, background_wait_thread, context) == 0)
		pthread_detach(thread);
	else
		free(context);
}

int host_save_checkpoint_store(const void *image, unsigned int size, const char *session_path, const char *target_path)
{
	static int told;
	struct timespec began, ended;
	int stored;

	if (!image)
		return 0;
	clock_gettime(CLOCK_MONOTONIC, &began);
	stored = save_writer_checkpoint_store(image, size, session_path, target_path);
	clock_gettime(CLOCK_MONOTONIC, &ended);
	/* (the game's thread only: once a run, so a log says which kind of game it was) */
	if (!target_path && !told)
	{
		told = 1;
		host_logf(HOST_LOG_INFO, "saved game: this game's checkpoints are not written to a saved game (no profile, co-op, "
			"a network game, a replay or scripted run, or saves.checkpoint_persist off)");
	}
	/* (a line a checkpoint: a log then shows where each fell among the frames, kept or not, and what it cost
	   the game's thread) */
	if (stored)
		host_logf(HOST_LOG_INFO, "saved game: checkpoint, %s; the game's thread kept it in %.1f ms",
			target_path ? "to be the saved game" : "not kept",
			(double)(ended.tv_sec - began.tv_sec) * 1e3 + (double)(ended.tv_nsec - began.tv_nsec) / 1e6);
	else
		host_logf(HOST_LOG_WARN, "saved game: no memory to keep a checkpoint of %u bytes; there is none to revert to", size);
	return stored;
}

int host_save_checkpoint_load(void *image, unsigned int size)
{
	return image ? save_writer_checkpoint_load(image, size) : 0;
}

int host_save_write_now(const char *session_path, const char *target_path, const void *image, unsigned int size)
{
	if (!session_path || !target_path || !image)
		return 0;
	return save_writer_write_now(session_path, target_path, image, size);
}

int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size)
{
	if (!session_path || !target_path || !data)
		return 0;
	return save_writer_replace_file(session_path, target_path, data, size);
}

void host_save_file_pending(int change)
{
	save_writer_file_pending(change > 0 ? 1 : -1);
}

int host_save_writes_pending(void)
{
	return !save_writer_wait(0);
}

int host_save_copy_file(const char *session_path, const char *from_path, const char *to_path)
{
	if (!session_path || !from_path || !to_path)
		return 0;
	return save_writer_copy_file(session_path, from_path, to_path);
}
