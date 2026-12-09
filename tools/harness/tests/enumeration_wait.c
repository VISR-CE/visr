/* The saved games' list file (the mapfile) while a listing writes it: the game's own listing and mapfile functions, pasted in
by tools/test_enumeration_wait.py, over a file in memory and real recursive mutexes. One thread is the launch's listing; another
is a menu that reads or changes an entry while the listing runs.

	probe wait NAME      a listing is under way and another thread calls the function NAME: it must come back only after the
	                     listing ended, and then succeed against the finished list
	probe own_thread     the listing's own thread reads an entry before it ended: the game's assertion still fires
	probe failed_start   a listing that could not make its file holds nothing: a reader is not kept waiting

Prints `waited=N ok=N` and exits 0, or dies on the assertion (SIGABRT). */
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <wchar.h>

typedef int boolean;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define FLAG(bit) (1u << (bit))
/* (not assert(): the test must fail the same way in a build with NDEBUG) */
#define match_assert(file, line, condition) do { if (!(condition)) { fprintf(stderr, "halt #%d: %s\n", line, #condition); abort(); } } while (0)
#define SAVED_GAME_FILES_MUTEX_TIMEOUT 1000
enum
{
	MAXIMUM_FILENAME_LENGTH = 255,
	MAX_GAMENAME = 64,
	NUMBER_OF_MEMORY_UNITS = 1,
	MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT = 8,
	_memory_unit_hard_drive = 0,
	_permission_read_bit = 0,
	_permission_write_bit,
	_error_silent = 2,
};

struct enumerated_saved_game_file
{
	char path[MAXIMUM_FILENAME_LENGTH + 1];
	wchar_t display_name[MAX_GAMENAME];
	short type, index;
	boolean read_only, valid;
};

/* the file in memory; `open` catches two users at once, which is what the mutex is for */
struct file_reference { int unused; };
static struct { unsigned char bytes[16 * sizeof(struct enumerated_saved_game_file)]; unsigned long size, position; int open, fail_create, overlaps; } disk;

struct mutex_reference { pthread_mutex_t lock; };
static struct mutex_reference general_lock, mapfile_lock;
static struct
{
	struct file_reference memory_unit_mapfile;
	struct mutex_reference *general_mutex, *mapfile_mutex;
	short next_enumerated_profile_index;
	boolean enumeration_in_progress;
} saved_game_files_globals = { {0}, &general_lock, &mapfile_lock, NONE, FALSE };
static char const *memory_unit_mapfile_path[NUMBER_OF_MEMORY_UNITS] = { "mapfile" };

static boolean take_mutex(struct mutex_reference *mutex, unsigned long timeout) { (void)timeout; return pthread_mutex_lock(&mutex->lock) == 0; }
static void release_mutex(struct mutex_reference *mutex) { pthread_mutex_unlock(&mutex->lock); }
static void error(int priority, char const *format, ...) { (void)priority; (void)format; }
static void player_ui_post_saved_game_file_deleted(long index) { (void)index; }
static void player_ui_post_saved_game_files_unknown_change(void) {}

static struct file_reference *file_reference_create_from_path(struct file_reference *file, char const *path, boolean directory)
{
	(void)path; (void)directory;
	return file;
}
static boolean file_create(struct file_reference *file) { (void)file; if (disk.fail_create) return FALSE; disk.size = 0; return TRUE; }
static boolean file_open(struct file_reference *file, unsigned long permissions)
{
	(void)file; (void)permissions;
	if (disk.open++)
		disk.overlaps++;
	disk.position = 0;
	return TRUE;
}
static boolean file_close(struct file_reference *file) { (void)file; disk.open--; return TRUE; }
static unsigned long file_get_eof(struct file_reference *file) { (void)file; return disk.size; }
static boolean file_get_size(struct file_reference *file, unsigned long *size) { (void)file; *size = disk.size; return TRUE; }
static boolean file_set_eof(struct file_reference *file, unsigned long size) { (void)file; disk.size = size; return TRUE; }
static boolean file_set_position(struct file_reference *file, unsigned long position) { (void)file; disk.position = position; return TRUE; }
static boolean file_read(struct file_reference *file, unsigned long count, void *buffer)
{
	(void)file;
	if (disk.position + count > disk.size)
		return FALSE;
	memcpy(buffer, disk.bytes + disk.position, count);
	disk.position += count;
	return TRUE;
}
static boolean file_write(struct file_reference *file, unsigned long count, void const *buffer)
{
	(void)file;
	if (disk.position + count > sizeof(disk.bytes))
		return FALSE;
	memcpy(disk.bytes + disk.position, buffer, count);
	disk.position += count;
	if (disk.position > disk.size)
		disk.size = disk.position;
	return TRUE;
}
static boolean file_read_from_position(struct file_reference *file, unsigned long position, unsigned long count, void *buffer)
{
	return file_set_position(file, position) && file_read(file, count, buffer);
}
static boolean file_write_to_position(struct file_reference *file, unsigned long position, unsigned long count, void const *buffer)
{
	return file_set_position(file, position) && file_write(file, count, buffer);
}

static boolean enumerate_saved_game_files_start(word memory_unit);
static boolean enumerate_saved_game_files_end(word memory_unit);
static boolean enumerate_saved_game_file(struct enumerated_saved_game_file *file);
static boolean get_nth_entry_in_mapfile(word memory_unit_index, word n, struct enumerated_saved_game_file *file);
static boolean set_nth_entry_in_mapfile(word memory_unit_index, word n, struct enumerated_saved_game_file *file);
static boolean append_entry_to_mapfile(word memory_unit_index, struct enumerated_saved_game_file *file, long *profile_index);
static boolean remove_nth_entry_in_mapfile(word memory_unit_index, word n, long deleted_index);

/* PRODUCTION FUNCTIONS */

enum { LISTED = 3 };
static char const *accessor;
static volatile int listing_ended, came_back_early, accessor_ok;

static void entry_named(struct enumerated_saved_game_file *file, char const *path)
{
	memset(file, 0, sizeof(*file));
	snprintf(file->path, sizeof(file->path), "%s", path);
	file->valid = TRUE;
}

/* the menu's thread: one call of the function under test, against the list the listing leaves (LISTED entries) */
static void *other_thread(void *unused)
{
	struct enumerated_saved_game_file file;
	long index = NONE;
	boolean ok = FALSE;

	(void)unused;
	entry_named(&file, "changed");
	if (!strcmp(accessor, "get_nth_entry_in_mapfile"))
		ok = get_nth_entry_in_mapfile(_memory_unit_hard_drive, LISTED - 1, &file) && !strcmp(file.path, "listed 2");
	else if (!strcmp(accessor, "set_nth_entry_in_mapfile"))
		ok = set_nth_entry_in_mapfile(_memory_unit_hard_drive, LISTED - 1, &file) && disk.size == LISTED * sizeof(file);
	else if (!strcmp(accessor, "append_entry_to_mapfile"))
		ok = append_entry_to_mapfile(_memory_unit_hard_drive, &file, &index) && index == LISTED;
	else if (!strcmp(accessor, "remove_nth_entry_in_mapfile"))
		ok = remove_nth_entry_in_mapfile(_memory_unit_hard_drive, 0, 0) && disk.size == (LISTED - 1) * sizeof(file);
	else
	{
		fprintf(stderr, "the probe has no call for %s\n", accessor);
		exit(3);
	}
	if (!listing_ended)
		came_back_early = 1;
	accessor_ok = ok;
	return NULL;
}

int main(int argc, char **argv)
{
	pthread_mutexattr_t recursive;
	struct enumerated_saved_game_file file;
	pthread_t thread;
	int index;

	/* (the game's mutexes are Win32's: the thread that holds one may take it again) */
	pthread_mutexattr_init(&recursive);
	pthread_mutexattr_settype(&recursive, PTHREAD_MUTEX_RECURSIVE);
	pthread_mutex_init(&general_lock.lock, &recursive);
	pthread_mutex_init(&mapfile_lock.lock, &recursive);
	if (argc < 2)
		return 2;
	accessor = argc > 2 ? argv[2] : "get_nth_entry_in_mapfile";
	if (!strcmp(argv[1], "failed_start"))
	{
		/* an earlier, whole list is on the disk; the new listing cannot replace it */
		assert(enumerate_saved_game_files_start(_memory_unit_hard_drive));
		for (index = 0; index < LISTED; index++)
		{
			char path[32];

			snprintf(path, sizeof(path), "listed %d", index);
			entry_named(&file, path);
			assert(enumerate_saved_game_file(&file));
		}
		assert(enumerate_saved_game_files_end(_memory_unit_hard_drive));
		disk.fail_create = 1;
		assert(!enumerate_saved_game_files_start(_memory_unit_hard_drive));
		listing_ended = 1;
		pthread_create(&thread, NULL, other_thread, NULL);
		pthread_join(thread, NULL);
		printf("waited=0 ok=%d\n", accessor_ok);
		return accessor_ok ? 0 : 1;
	}
	assert(enumerate_saved_game_files_start(_memory_unit_hard_drive));
	if (!strcmp(argv[1], "own_thread"))
	{
		get_nth_entry_in_mapfile(_memory_unit_hard_drive, 0, &file);
		printf("the listing's own thread read an entry of a list it had not finished\n");
		return 1;
	}
	pthread_create(&thread, NULL, other_thread, NULL);
	for (index = 0; index < LISTED; index++)
	{
		char path[32];

		/* (long enough for the other thread to reach the list; it is not what the result rests on: `came_back_early`
		is read from a call that returned, whenever that was) */
		usleep(100 * 1000);
		snprintf(path, sizeof(path), "listed %d", index);
		entry_named(&file, path);
		assert(enumerate_saved_game_file(&file));
	}
	listing_ended = 1;
	assert(enumerate_saved_game_files_end(_memory_unit_hard_drive));
	pthread_join(thread, NULL);
	printf("waited=%d ok=%d overlaps=%d\n", !came_back_early, accessor_ok, disk.overlaps);
	return !came_back_early && accessor_ok && !disk.overlaps ? 0 : 1;
}
