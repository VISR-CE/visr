/* The game's file search (find_files_start, find_files_next) on two threads at once: the functions and the search
state are pasted in from source/tag_files/files_windows.c by tools/test_file_search_threads.py, over a directory
listing in memory whose handles notice a second close and a read after a close.

	probe together   two threads each list their own folder ROUNDS times, starting together
	probe alone      one thread does the same (the control: the stand-ins themselves are right)

Each thread must get exactly its own folder's files, every handle must be closed once, and none read once closed.
Prints `wrong=N closed_twice=N read_closed=N open=N` and exits 0 when all are 0, else 1. Built with ThreadSanitizer,
which also reports a search state two threads share. */
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sched.h>

typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define FLAG(bit) (1u << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define VALID_FLAGS(flags, count) (((flags) & ~(FLAG(count) - 1)) == 0)
#define match_assert(file, line, condition) do { if (!(condition)) { fprintf(stderr, "halt #%d: %s\n", line, #condition); abort(); } } while (0)
#define csstrcmp strcmp
#define csstrcpy strcpy
#define csmemcpy memcpy
#define INVALID_HANDLE_VALUE ((void *)-1)
#define FILE_ATTRIBUTE_DIRECTORY 0x10
enum
{
	MAXIMUM_FILENAME_LENGTH = 255,
	MAXIMUM_SEARCH_DEPTH = 8,
	_find_files_recursive_bit = 0,
	_find_files_enumerate_directories_bit,
	NUMBER_OF_FIND_FILES_FLAGS,
	has_filename_bit = 0,
	FILES_IN_A_FOLDER = 24,
	ROUNDS = 400,
	LIVE_HANDLE = 0x66696e64,
};

struct file_last_modification_date { unsigned long low, high; };
typedef struct
{
	unsigned long dwFileAttributes;
	struct file_last_modification_date ftLastWriteTime;
	char cFileName[260];
} WIN32_FIND_DATAA;
struct file_reference_info
{
	unsigned long flags;
	short location;
	char path[MAXIMUM_FILENAME_LENGTH + 1];
};
struct file_reference { struct file_reference_info info; };
#define file_reference_get_const_info(reference) (&(reference)->info)

/* ---------- the listing in memory: folder "a" holds a00..a23, folder "b" holds b00..b23 */

struct listing { int signature; char folder; int next; };
static atomic_int closed_twice, read_closed, open_handles;

static void entry_fill(struct listing *listing, WIN32_FIND_DATAA *data)
{
	data->dwFileAttributes = 0;
	snprintf(data->cFileName, sizeof(data->cFileName), "%c%02d", listing->folder, listing->next++);
	sched_yield(); /* (a real listing reads the disk here: time for the other thread to run) */
}

/* Closed listings are kept, never freed, so a second close or a read after a close is counted here and is not a
fault in the allocator that hides which rule was broken. */
static void *FindFirstFileA(const char *pattern, WIN32_FIND_DATAA *data)
{
	struct listing *listing = malloc(sizeof(*listing));

	listing->signature = LIVE_HANDLE;
	listing->folder = pattern[0];
	listing->next = 0;
	atomic_fetch_add(&open_handles, 1);
	entry_fill(listing, data);
	return listing;
}

static int FindNextFileA(void *handle, WIN32_FIND_DATAA *data)
{
	struct listing *listing = handle;

	if (__atomic_load_n(&listing->signature, __ATOMIC_SEQ_CST) != LIVE_HANDLE)
	{
		atomic_fetch_add(&read_closed, 1);
		return 0;
	}
	if (listing->next >= FILES_IN_A_FOLDER)
		return 0;
	entry_fill(listing, data);
	return 1;
}

static int CloseHandle(void *handle)
{
	struct listing *listing = handle;

	if (__atomic_exchange_n(&listing->signature, 0, __ATOMIC_SEQ_CST) != LIVE_HANDLE)
	{
		atomic_fetch_add(&closed_twice, 1);
		return 0;
	}
	atomic_fetch_sub(&open_handles, 1);
	return 1;
}

static void file_location_get_full_path(short location, const char *path, char *full_path)
{
	(void)location;
	strcpy(full_path, path);
}

static void file_path_add_name(char *path, const char *name)
{
	if (*path)
		strcat(path, "\\");
	strcat(path, name);
}

static void file_path_remove_name(char *path)
{
	char *separator = strrchr(path, '\\');

	*(separator ? separator : path) = 0;
}

static void file_reference_create(struct file_reference *file, short location)
{
	memset(file, 0, sizeof(*file));
	file->info.location = location;
}

static void file_reference_add_directory(struct file_reference *file, const char *directory)
{
	file_path_add_name(file->info.path, directory);
}

static void file_reference_set_name(struct file_reference *file, const char *name)
{
	file_path_add_name(file->info.path, name);
}

/* PRODUCTION SEARCH */

/* ---------- the two threads */

static atomic_int wrong;
/* (both threads leave the line together: a count they spin on, since macOS has no pthread_barrier) */
static atomic_int waiting, wanted;

static void start_line(void)
{
	atomic_fetch_add(&waiting, 1);
	while (atomic_load(&waiting) < atomic_load(&wanted))
		sched_yield();
}

static void *lister(void *argument)
{
	char folder = *(const char *)argument;
	struct file_reference directory, file;
	int round, count;

	memset(&directory, 0, sizeof(directory));
	directory.info.path[0] = folder;
	start_line();
	for (round = 0; round < ROUNDS; round++)
	{
		find_files_start(0, &directory);
		for (count = 0; find_files_next(&file, NULL); count++)
		{
			char expected[16];

			snprintf(expected, sizeof(expected), "%c\\%c%02d", folder, folder, count);
			if (strcmp(file.info.path, expected))
				atomic_fetch_add(&wrong, 1);
		}
		if (count != FILES_IN_A_FOLDER)
			atomic_fetch_add(&wrong, 1);
	}
	return NULL;
}

int main(int argc, char **argv)
{
	pthread_t threads[2];
	int count = argc > 1 && !strcmp(argv[1], "alone") ? 1 : 2, index;
	static const char folders[2] = { 'a', 'b' };

	atomic_store(&wanted, count);
	for (index = 0; index < count; index++)
		pthread_create(&threads[index], NULL, lister, (void *)&folders[index]);
	for (index = 0; index < count; index++)
		pthread_join(threads[index], NULL);
	printf("wrong=%d closed_twice=%d read_closed=%d open=%d\n", atomic_load(&wrong), atomic_load(&closed_twice),
		atomic_load(&read_closed), atomic_load(&open_handles));
	return atomic_load(&wrong) || atomic_load(&closed_twice) || atomic_load(&read_closed) || atomic_load(&open_handles);
}
