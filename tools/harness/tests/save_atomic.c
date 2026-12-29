/* The game's own writes of a profile and a game type (the production functions, pasted in below), against real
   files in a temporary folder, with the process ended or a call failed at any step that changes the disk.

   A step is one call that changes the disk: the game's file layer here (file_create, file_write) and the host
   writer's I/O table (a new temporary file, a write, a sync, a rename, a folder's sync). The run is told one
   step and what happens there: the process ends before it ("kill"), ends partway through its bytes ("tear"), or
   the call fails ("fail"). What the files then hold is the test's to judge (tools/test_save_atomic.py). */
#define _POSIX_C_SOURCE 200809L
#define _XOPEN_SOURCE 700 /* nftw (save_model.h) */
#define _DARWIN_C_SOURCE 1
#include "test_wait.h"
#include "halo_saved_game_names.h"
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>
#include <wchar.h>
#ifdef SAVE_ATOMIC_HOST_WRITER
#include "save_writer.h"
#endif

typedef int boolean;
typedef unsigned char byte;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define __stdcall
#define FLAG(bit) (1u << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define match_assert(file, line, condition) assert(condition)
#define match_vassert(file, line, condition, message) assert(condition)
#define csmemset memset
#define csmemcpy memcpy
#define csmemcmp memcmp
#define _snprintf snprintf
#define CREATE_NEW 1
#define DEFAULT_LOOK_SENSITIVITY 3
#define INVALID_HANDLE_VALUE ((HANDLE)(intptr_t)-1)
#define MAXIMUM_EMPTY_SAVES_RECLAIMED 8
#define MAXIMUM_RENAMES_FINISHED 8
#define SAVED_GAME_FILES_MUTEX_TIMEOUT 1000
#define csstrncpy strncpy
#define csstrncat strncat
#define csstrcmp strcmp
#define _stricmp strcasecmp
#define ustrcmp wcscmp
#define ustrlen wcslen
#define ustrncmp wcsncmp
#define csstrcmp strcmp
typedef void *HANDLE;
typedef boolean BOOL;
typedef unsigned int DWORD;
#define MAX_PATH 260
#define GENERIC_READ 1
#define OPEN_EXISTING 3
#define ERROR_ALREADY_EXISTS 183
#define ERROR_FILE_NOT_FOUND 2
#ifdef SAVE_MODEL
#define WINAPI
#define GENERIC_WRITE 2
#define CREATE_ALWAYS 2
#define ERROR_SUCCESS 0
#define ERROR_PATH_NOT_FOUND 3
#define ERROR_ACCESS_DENIED 5
#define ERROR_NOT_ENOUGH_MEMORY 8
#define ERROR_NO_MORE_FILES 18
#define ERROR_DISK_FULL 112
#define ERROR_INSUFFICIENT_BUFFER 122
#define FILE_ATTRIBUTE_DIRECTORY 16
#define SAVE_DATA_DIRECTORY "UDATA"
typedef unsigned int UINT;
typedef char *LPSTR;
typedef const char *LPCSTR;
typedef wchar_t WCHAR;
typedef const wchar_t *LPCWSTR;
#endif
#define SAVE_META_FILE "SaveMeta.xbx"
enum
{
	SAVED_GAME_FILE_BLOCK_SIZE = 512,
	MAXIMUM_FILENAME_LENGTH = 255,
	MAX_GAMENAME = 64,
	MAXIMUM_SAVED_GAME_NAME_LENGTH = 64,
	NUMBER_OF_MEMORY_UNITS = 1,
	MAXIMUM_PLAYER_PROFILE_NAME_LENGTH = 12,
	MAXIMUM_GAME_VARIANT_NAME_LENGTH = 24,
	NUMBER_OF_SINGLE_PLAYER_LEVELS = 10,
	NUMBER_OF_GAME_DIFFICULTY_LEVELS = 4,
	NUMBER_OF_DEFAULT_PROFILES = 1,
	NUMBER_OF_SAVED_GAME_FILE_TYPES = 2,
	MAXIMUM_GAMEPADS = 4,
	MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT = 8,
	MEMORY_UNIT_ROOT_PATH_SIZE = 16,
	PERSIST_PATH_SIZE = 1024,
	_memory_unit_hard_drive = 0,
	_saved_game_file_type_player_profile = 0,
	_saved_game_file_type_game_variant,
	_saved_game_file_system_ok = 0,
	_saved_game_file_system_out_of_disk_space,
	_saved_game_file_system_too_many_saved_games,
	_button_preset_standard = 0,
	_joystick_preset_standard = 0,
	_game_variant_is_system_default_bit = 0,
	_permission_read_bit = 0,
	_permission_write_bit,
	_error_silent = 2,
};
#define SAVED_GAME_FILE_INDEX_TYPE(profile_index) ((profile_index)&0xF)
#define SAVED_GAME_FILE_INDEX_MEMORY_UNIT(profile_index) (((profile_index)>>8)&0xFF)
#define SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index) (((profile_index)>>16)&0xFFF)

typedef struct _XCALCSIG_SIGNATURE { byte bytes[20]; } XCALCSIG_SIGNATURE;
struct player_profile
{
	wchar_t player_name[MAXIMUM_PLAYER_PROFILE_NAME_LENGTH];
	long primary_color_index, last_single_player_map_played, flags;
	struct
	{
		int look_sensitivity, invert_look, flight_stick_aircraft_controls, ingame_help_disabled, vibration_disabled;
		int button_preset, joystick_preset;
	} controller_settings;
	byte single_player_map_flags[NUMBER_OF_SINGLE_PLAYER_LEVELS];
};
struct player_profile_file_block
{
	struct player_profile profile;
	XCALCSIG_SIGNATURE checksum;
	byte padding[SAVED_GAME_FILE_BLOCK_SIZE - sizeof(struct player_profile) - sizeof(XCALCSIG_SIGNATURE)];
};
#define PLAYER_PROFILE_CHECKSUM_DATA_SIZE ((word)sizeof(struct player_profile))
#define PLAYER_INPUT_REGION_OFFSET (sizeof(struct player_profile) + sizeof(XCALCSIG_SIGNATURE))
#define PLAYER_INPUT_REGION_SIZE (SAVED_GAME_FILE_BLOCK_SIZE - PLAYER_INPUT_REGION_OFFSET)
struct player_input_profile { byte values[32]; };
struct player_profile_write_request { long player_profile_index; struct player_profile profile; };
static struct { boolean write_base, write_input; struct player_input_profile input; } player_profile_input_request;

struct game_variant
{
	wchar_t human_readable_game_description[MAXIMUM_GAME_VARIANT_NAME_LENGTH];
	short flags;
	byte rules[22];
};
#define PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE ((word)sizeof(struct game_variant))
/* (the options' fields are not read here: only where they go in the block, and what stays there) */
struct game_variant_options { int unused; };
struct playlist_profile_options_header { uint32_t magic; word version, size; };
enum { PLAYLIST_PROFILE_OPTIONS_OFFSET = OPTIONS_OFFSET, PLAYLIST_PROFILE_OPTIONS_MAGIC = OPTIONS_MAGIC,
	PLAYLIST_PROFILE_OPTIONS_VERSION = OPTIONS_VERSION };
static void playlist_profile_options_to_block(byte *block, const struct game_variant_options *options);
static boolean playlist_profile_options_keep_newer(byte *block, const byte *old_block);
struct playlist_profile_write_request { long playlist_profile_index; struct game_variant variant; };
static struct game_variant_options playlist_profile_write_options;

struct enumerated_saved_game_file
{
	char path[MAXIMUM_FILENAME_LENGTH + 1];
	wchar_t display_name[MAX_GAMENAME];
	short type, index;
	boolean read_only, valid;
};
struct mutex_reference { int taken; };
struct thread_reference { int unused; };
static struct mutex_reference the_mutex;
static struct { boolean memory_units_dirty; struct mutex_reference *general_mutex; } saved_game_files_globals = { FALSE, &the_mutex };
static struct
{
	struct player_profile_write_request write_request;
	struct thread_reference *thread;
} player_profile_globals;
static struct
{
	struct playlist_profile_write_request thread_input;
	struct thread_reference *thread;
} playlist_profile_globals;
typedef struct { DWORD dwFileAttributes; char cFileName[260]; } WIN32_FIND_DATAA;
typedef struct
{
	WIN32_FIND_DATAA wfd;
	char szSaveGameDirectory[260];
	wchar_t szSaveGameName[128];
} XGAME_FIND_DATA, *PXGAME_FIND_DATA;
static wchar_t *memory_unit_root_path[1] = { L"u:\\" };

/* ---- the run's fault */

static char root[512];
static const char *fault_kind = "none";
static int fault_step, steps, deletes, pending, threads_fail;

enum { STEP_GO, STEP_FAIL, STEP_TEAR };
/* a torn write gets this part of its bytes to the disk: a record and the start of the checksum after it */
enum { TORN_PART = 4 };

/* one more call that changes the disk; writes may be torn */
static int mutex_held, steps_without_mutex;

#ifdef SAVE_MODEL
static void model_note_step(int is_write);
static void model_power_cut(void);
#endif

static int step(int is_write)
{
	steps++;
#ifdef SAVE_MODEL
	model_note_step(is_write);
	/* a disk that is full stays full */
	if (!strcmp(fault_kind, "full"))
		return is_write && steps >= fault_step ? STEP_FAIL : STEP_GO;
#endif
	steps_without_mutex += !mutex_held;
	if (steps != fault_step)
		return STEP_GO;
	if (!strcmp(fault_kind, "fail"))
		return STEP_FAIL;
	if (!strcmp(fault_kind, "tear") && is_write)
		return STEP_TEAR;
#ifdef SAVE_MODEL
	if (!strcmp(fault_kind, "power") || !strcmp(fault_kind, "zeros"))
		model_power_cut();
#endif
	/* the app is ended here: nothing is flushed or closed for it */
	_exit(9);
}

static void error(int priority, const char *format, ...)
{
	va_list arguments;

	(void)priority;
	va_start(arguments, format);
	vfprintf(stderr, format, arguments);
	va_end(arguments);
	fputc('\n', stderr);
}

/* u:\UDATA\P\blam.sav is <root>/u/UDATA/P/blam.sav */
static void host_path_of(const char *xbox_path, char *host_path, size_t size)
{
	size_t length = (size_t)snprintf(host_path, size, "%s/%c", root, xbox_path[0]);
	const char *cursor = xbox_path + 2;

	assert(xbox_path[1] == ':' && length < size);
	for (; *cursor && length + 1 < size; cursor++)
		host_path[length++] = *cursor == '\\' ? '/' : *cursor;
	while (length && host_path[length - 1] == '/')
		length--;
	host_path[length] = 0;
}

/* ---- the game's file layer, on real files */

struct file_reference { char path[1024]; int descriptor; };

static struct file_reference *file_reference_create_from_path(struct file_reference *file, const char *path, boolean is_directory)
{
	(void)is_directory;
	host_path_of(path, file->path, sizeof(file->path));
	file->descriptor = -1;
	return file;
}

static boolean file_exists(const struct file_reference *file) { return access(file->path, F_OK) == 0; }

/* an empty file, in place of whatever was there (CREATE_ALWAYS) */
static boolean file_create(struct file_reference *file)
{
	int descriptor;

	if (step(0) == STEP_FAIL)
		return FALSE;
	descriptor = open(file->path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (descriptor < 0)
		return FALSE;
	close(descriptor);
	return TRUE;
}

static boolean file_open(struct file_reference *file, unsigned long permissions)
{
	file->descriptor = open(file->path, (permissions & FLAG(_permission_write_bit)) ? O_RDWR : O_RDONLY);
	return file->descriptor >= 0;
}

static boolean file_close(struct file_reference *file)
{
	int closed = file->descriptor >= 0 && close(file->descriptor) == 0;

	file->descriptor = -1;
	return closed;
}

static boolean file_set_position(const struct file_reference *file, unsigned long position)
{
	return lseek(file->descriptor, (off_t)position, SEEK_SET) == (off_t)position;
}

static boolean file_read(const struct file_reference *file, unsigned long count, void *buffer)
{
	return read(file->descriptor, buffer, count) == (ssize_t)count;
}

static boolean file_write(const struct file_reference *file, unsigned long count, const void *buffer)
{
	int action = step(1);

	if (action == STEP_FAIL)
		return FALSE;
	if (action == STEP_TEAR)
	{
		(void)!write(file->descriptor, buffer, count / TORN_PART);
		_exit(9);
	}
	return write(file->descriptor, buffer, count) == (ssize_t)count;
}

static unsigned long file_get_eof(const struct file_reference *file)
{
	struct stat status;

	return fstat(file->descriptor, &status) == 0 ? (unsigned long)status.st_size : 0;
}

/* ---- the desktop builds' writer (posix_replace_file, the real one): the test renames its calls to these, so
each call that changes the disk is a step as well */

/* the writer's own temporary file, beside its target: every target is under the folder pytest made for the run
   (tmp_path, removed by pytest), so this makes no folder or file of the test's own (test_harness_tmp_clean.py) */
static int (*const writer_mkstemp)(char *) = mkstemp;

static int fault_mkstemp(char *template)
{
	if (step(0) == STEP_FAIL)
	{
		errno = EACCES;
		return -1;
	}
	return writer_mkstemp(template);
}

static ssize_t fault_write(int descriptor, const void *buffer, size_t count)
{
	int action = step(1);

	if (action == STEP_FAIL)
	{
		errno = EIO;
		return -1;
	}
	if (action == STEP_TEAR)
	{
		(void)!write(descriptor, buffer, count / TORN_PART);
		_exit(9);
	}
	return write(descriptor, buffer, count);
}

static int fault_fsync(int descriptor)
{
	if (step(0) == STEP_FAIL)
	{
		errno = EIO;
		return -1;
	}
	return fsync(descriptor);
}

static int fault_rename(const char *from, const char *to)
{
	if (step(0) == STEP_FAIL)
	{
		errno = EIO;
		return -1;
	}
	return rename(from, to);
}

/* ---- the host's writer (port/runtime/save_writer.c, the real one), with the same steps in its I/O */

#ifdef SAVE_ATOMIC_HOST_WRITER
static int io_open(void *context, const char *path, int create)
{
	if (create && step(0) == STEP_FAIL)
		return -1;
	return save_writer_posix_io.open(context, path, create);
}

static int io_write_at(void *context, int file, const void *data, size_t size, long long offset)
{
	int action = step(1);

	if (action == STEP_FAIL)
		return -1;
	if (action == STEP_TEAR)
	{
		save_writer_posix_io.write_at(context, file, data, size / TORN_PART, offset);
		_exit(9);
	}
	return save_writer_posix_io.write_at(context, file, data, size, offset);
}

static int io_full_sync(void *context, int file)
{
	return step(0) == STEP_FAIL ? -1 : save_writer_posix_io.full_sync(context, file);
}

static int io_sync_folder(void *context, int folder)
{
	return step(0) == STEP_FAIL ? -1 : save_writer_posix_io.sync_folder(context, folder);
}

static int io_rename(void *context, const char *from, const char *to)
{
	return step(0) == STEP_FAIL ? -1 : save_writer_posix_io.rename(context, from, to);
}

static struct save_writer_io fault_io;

static void writer_log(int warning, const char *line) { (void)warning; fprintf(stderr, "%s\n", line); }

/* fake: the host's import is the real writer with the faulting I/O table */
int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size)
{
	return save_writer_replace_file(session_path, target_path, data, size);
}

/* fake: the host's import is the real writer with the faulting I/O table */
int host_save_copy_file(const char *session_path, const char *from_path, const char *to_path)
{
	return save_writer_copy_file(session_path, from_path, to_path);
}

/* fake: the host's import is the real writer */
int host_save_writes_pending(void) { return !save_writer_wait(0); }
#endif

/* fake: the game's paths are under the run's folder */
void platform_translate_path(const char *xbox_path, char *host_path, unsigned long host_path_size)
{
	host_path_of(xbox_path, host_path, host_path_size);
}

/* ---- the rest of the game the functions call */

static struct enumerated_saved_game_file entries[MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT];
static long entry_count;

/* the files' mutex: counted (above), and refused when the run says another thread holds it */
static int mutex_refused;
static boolean saved_game_files_take_mutex(void) { if (mutex_refused) return FALSE; mutex_held++; return TRUE; }
static void saved_game_files_release_mutex(void) { mutex_held--; }
static boolean take_mutex(struct mutex_reference *mutex, long timeout) { (void)timeout; mutex->taken++; mutex_held++; return TRUE; }
static void release_mutex(struct mutex_reference *mutex) { mutex->taken--; mutex_held--; }
static short saved_game_perform_file_system_checks(void) { return _saved_game_file_system_ok; }
static void display_error_abort_to_dashboard_deferred(short code, boolean fatal) { (void)code; (void)fatal; }
static void display_error_deferred(short code, short controller, boolean a, boolean b) { (void)code; (void)controller; (void)a; (void)b; }
#ifdef SAVE_MODEL
static void game_state_create_persistent_storage(const char *directory);
#else
static void game_state_create_persistent_storage(const char *directory) { (void)directory; }
#endif
static const char *game_state_get_persistent_storage_filename(void) { return "savegame.bin"; }
static void game_engine_variant_cleanup(struct game_variant *variant) { (void)variant; }
static void saved_game_persist_write_pending(boolean began) { pending += began ? 1 : -1; }
static long count_enumerated_profiles_in_mapfile(word memory_unit) { (void)memory_unit; return entry_count; }
static short enumerate_default_profiles(void) { return 0; }
static void player_ui_post_saved_game_files_relisted(void) { }
static int usnprintf(wchar_t *buffer, long count, const wchar_t *format, ...) { (void)count; (void)format; buffer[0] = 0; return 0; }
static long build_saved_game_file_index(word type, word memory_unit, long n, boolean read_only, boolean valid)
{
	(void)read_only; (void)valid;
	return (long)type | ((long)memory_unit << 8) | (n << 16);
}

/* the write threads run to their end inside create_thread, or are never made */
static boolean create_thread(word flags, unsigned long (*function)(void *), void *input, struct thread_reference **thread)
{
	static struct thread_reference made;

	(void)flags;
	if (threads_fail)
		return FALSE;
	function(input);
	*thread = &made;
	return TRUE;
}
static boolean thread_has_exited(struct thread_reference *thread) { (void)thread; return TRUE; }
static void dispose_thread(struct thread_reference *thread) { (void)thread; }

static wchar_t *ustrncpy(wchar_t *destination, const wchar_t *source, long count)
{
	long index = 0;

	for (; index < count && source[index]; index++)
		destination[index] = source[index];
	for (; index < count; index++)
		destination[index] = 0;
	return destination;
}

static char *wide_to_ascii(const wchar_t *wide, char *ascii, long size)
{
	long index = 0;

	for (; index + 1 < size && wide[index]; index++)
		ascii[index] = (char)wide[index];
	ascii[index] = 0;
	return ascii;
}

/* the game's is a keyed hash; any function of the bytes shows a block that is half one write and half another */
static void saved_game_file_generate_checksum(const void *buffer, word size, struct _XCALCSIG_SIGNATURE *checksum)
{
	const byte *bytes = buffer;
	unsigned sum = 17;
	word index;

	for (index = 0; index < size; index++)
		sum = sum * 31 + bytes[index];
	for (index = 0; index < sizeof(checksum->bytes); index++)
		checksum->bytes[index] = (byte)(sum >> (index % 4 * 8)) ^ (byte)index;
}

/* the checksum of builds before the signature: another function of the bytes */
static void crc_new(unsigned long *crc) { *crc = 0x5eed; }
static void crc_checksum_buffer(unsigned long *crc, const void *buffer, long size)
{
	const byte *bytes = buffer;
	long index;

	for (index = 0; index < size; index++)
		*crc = *crc * 131 + bytes[index];
}

static boolean get_nth_entry_in_mapfile(word memory_unit, word n, struct enumerated_saved_game_file *file)
{
	(void)memory_unit;
	if (n >= entry_count)
		return FALSE;
	*file = entries[n];
	return TRUE;
}

static boolean set_nth_entry_in_mapfile(word memory_unit, word n, struct enumerated_saved_game_file *file)
{
	(void)memory_unit;
	if (n >= entry_count)
		return FALSE;
	entries[n] = *file;
	return TRUE;
}

static boolean append_entry_to_mapfile(word memory_unit, struct enumerated_saved_game_file *file, long *profile_index)
{
	(void)memory_unit;
	entries[entry_count] = *file;
	*profile_index = entry_count++;
	return TRUE;
}

/* a listing starts the mapfile again */
static boolean enumerate_saved_game_files_start(word memory_unit) { (void)memory_unit; entry_count = 0; return TRUE; }
static boolean enumerate_saved_game_files_end(word memory_unit) { (void)memory_unit; return TRUE; }
static boolean enumerate_saved_game_file(struct enumerated_saved_game_file *file)
{
	if (entry_count >= MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT)
		return FALSE;
	file->index = (short)entry_count;
	entries[entry_count++] = *file;
	return TRUE;
}

static boolean saved_game_file_open(struct file_reference *file, long profile_index)
{
	struct enumerated_saved_game_file entry;

	return get_nth_entry_in_mapfile(0, (word)SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index), &entry) &&
		file_reference_create_from_path(file, entry.path, FALSE) &&
		file_open(file, FLAG(_permission_read_bit) | FLAG(_permission_write_bit));
}

static boolean saved_game_file_close(struct file_reference *file, long profile_index)
{
	(void)profile_index;
	return file_close(file);
}

/* ---- saved game folders: u:\UDATA\<the display name>\, as real folders */

#ifdef SAVE_MODEL
#include "save_model.h"
#else
static void save_folder(const char *root_path, const wchar_t *name, char *directory, unsigned long size)
{
	char ascii[MAX_GAMENAME];

	snprintf(directory, size, "%sUDATA\\%s\\", root_path, wide_to_ascii(name, ascii, sizeof(ascii)));
}

/* 0 is success, as the Xbox's is; a name in use is refused (CREATE_NEW) */
static unsigned long XCreateSaveGame(const char *root_path, const wchar_t *name, int disposition, int flags, char *directory, unsigned long size)
{
	char path[1024];

	(void)flags;
	save_folder(root_path, name, directory, size);
	host_path_of(directory, path, sizeof(path));
	if (disposition == OPEN_EXISTING)
		return access(path, F_OK) == 0 ? 0 : 1;
	if (step(0) == STEP_FAIL)
		return 1;
	if (mkdir(path, 0755) != 0)
		return 1;
	/* (the folder's name, as the Xbox's library keeps it: the one file a new folder has) */
	strcat(path, "/SaveMeta.xbx");
	fclose(fopen(path, "wb"));
	return 0;
}

/* the folder and everything in it, a file at a time, whatever the files are called (as the port's does, by
   listing the folder): an app can end between any two */
static unsigned long XDeleteSaveGame(const char *root_path, const wchar_t *name)
{
	char directory[300], path[1024], file[1400], names[16][256];
	struct dirent *entry;
	int count = 0, index;
	DIR *folder;

	save_folder(root_path, name, directory, sizeof(directory));
	host_path_of(directory, path, sizeof(path));
	folder = opendir(path);
	if (!folder)
		return 1;
	while ((entry = readdir(folder)) != NULL && count < 16)
		if (strcmp(entry->d_name, ".") && strcmp(entry->d_name, ".."))
			snprintf(names[count++], sizeof(names[0]), "%s", entry->d_name);
	closedir(folder);
	for (index = 0; index < count; index++)
	{
		snprintf(file, sizeof(file), "%s/%s", path, names[index]);
		if (step(0) != STEP_FAIL)
			unlink(file);
	}
	if (step(0) == STEP_FAIL)
		return 1;
	return rmdir(path) == 0 ? 0 : 1;
}

/* the game's removes the saved game's whole folder */
static boolean delete_enumerated_saved_game_file(long profile_index)
{
	deletes++;
	return XDeleteSaveGame("u:\\", entries[SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index)].display_name) == 0;
}

struct save_search { DIR *folder; };

static boolean XFindNextSaveGame(HANDLE handle, XGAME_FIND_DATA *data)
{
	struct save_search *search = handle;
	struct dirent *entry;

	while ((entry = readdir(search->folder)) != NULL)
	{
		long index = 0;

		if (entry->d_name[0] == '.')
			continue;
		snprintf(data->wfd.cFileName, sizeof(data->wfd.cFileName), "%s", entry->d_name);
		snprintf(data->szSaveGameDirectory, sizeof(data->szSaveGameDirectory), "u:\\UDATA\\%s\\", entry->d_name);
		for (; entry->d_name[index] && index < 127; index++)
			data->szSaveGameName[index] = (wchar_t)entry->d_name[index];
		data->szSaveGameName[index] = 0;
		return TRUE;
	}
	return FALSE;
}

static HANDLE XFindFirstSaveGame(const char *root_path, XGAME_FIND_DATA *data)
{
	static struct save_search search;
	char path[1024];

	(void)root_path;
	host_path_of("u:\\UDATA", path, sizeof(path));
	search.folder = opendir(path);
	if (!search.folder)
		return INVALID_HANDLE_VALUE;
	if (!XFindNextSaveGame(&search, data))
	{
		closedir(search.folder);
		return INVALID_HANDLE_VALUE;
	}
	return &search;
}

static boolean XFindClose(HANDLE handle)
{
	return closedir(((struct save_search *)handle)->folder) == 0;
}

/* a folder's own files ("u:\\UDATA\\name\\*"), for the listing's look into a folder */
static struct save_search file_search;

static boolean FindNextFileA(HANDLE handle, WIN32_FIND_DATAA *data)
{
	struct dirent *entry = readdir(((struct save_search *)handle)->folder);

	if (!entry)
		return FALSE;
	snprintf(data->cFileName, sizeof(data->cFileName), "%s", entry->d_name);
	return TRUE;
}

static HANDLE FindFirstFileA(const char *pattern, WIN32_FIND_DATAA *data)
{
	char directory[300], path[1024];

	snprintf(directory, sizeof(directory), "%.*s", (int)(strlen(pattern) - 1), pattern);
	host_path_of(directory, path, sizeof(path));
	file_search.folder = opendir(path);
	if (!file_search.folder)
		return INVALID_HANDLE_VALUE;
	if (!FindNextFileA(&file_search, data))
	{
		closedir(file_search.folder);
		return INVALID_HANDLE_VALUE;
	}
	return &file_search;
}

/* (a folder that is there lists "." at least, so a search that fails here is an error) */
static DWORD last_error = 5;
static DWORD GetLastError(void)
{
	return last_error;
}

static DWORD GetFileAttributesA(const char *xbox_path)
{
	char path[1024];

	host_path_of(xbox_path, path, sizeof(path));
	last_error = access(path, F_OK) == 0 ? 5 : ERROR_FILE_NOT_FOUND;
	return last_error == 5 ? 0 : (DWORD)-1;
}

/* (a file opened to be read, by the look into a folder: its descriptor and one) */
static HANDLE CreateFileA(const char *xbox_path, int access, int share, void *security, int disposition, int flags, void *template_file)
{
	char path[1024];
	int file;

	(void)access; (void)share; (void)security; (void)disposition; (void)flags; (void)template_file;
	host_path_of(xbox_path, path, sizeof(path));
	file = open(path, O_RDONLY);
	return file < 0 ? INVALID_HANDLE_VALUE : (HANDLE)(intptr_t)(file + 1);
}

static BOOL ReadFile(HANDLE handle, void *data, DWORD size, DWORD *size_read, void *overlapped)
{
	ssize_t count = read((int)(intptr_t)handle - 1, data, size);

	(void)overlapped;
	*size_read = count < 0 ? 0 : (DWORD)count;
	return count >= 0;
}

static boolean CloseHandle(HANDLE handle)
{
	if (handle != (HANDLE)&file_search)
		return close((int)(intptr_t)handle - 1) == 0;
	return closedir(((struct save_search *)handle)->folder) == 0;
}

#endif

/* the system's copy: the new file is written where it will stay, a piece at a time, with no sync */
static boolean CopyFileA(const char *from, const char *to, boolean fail_if_exists)
{
	char from_path[1024], to_path[1024];
	byte data[4096];
	size_t size;
	FILE *file;
	int action;

	(void)fail_if_exists;
	host_path_of(from, from_path, sizeof(from_path));
	host_path_of(to, to_path, sizeof(to_path));
	file = fopen(from_path, "rb");
	if (!file)
		return FALSE;
	size = fread(data, 1, sizeof(data), file);
	fclose(file);
	if (step(0) == STEP_FAIL)
		return FALSE;
	file = fopen(to_path, "wb");
	if (!file)
		return FALSE;
	action = step(1);
	if (action == STEP_TEAR)
	{
		fwrite(data, 1, size / TORN_PART, file);
		fflush(file);
		_exit(9);
	}
	if (action == STEP_GO)
		fwrite(data, 1, size, file);
	fclose(file);
	return action == STEP_GO;
}

static int player_input_block_merge(const unsigned char *old_block, const unsigned char *base,
	const struct player_input_profile *input, unsigned char *block)
{
	if (!old_block && !base)
		return 0;
	if (old_block)
		memcpy(block, old_block, SAVED_GAME_FILE_BLOCK_SIZE);
	else
		memset(block, 0, SAVED_GAME_FILE_BLOCK_SIZE);
	if (base)
		memcpy(block, base, PLAYER_INPUT_REGION_OFFSET);
	if (input)
		memcpy(block + PLAYER_INPUT_REGION_OFFSET, input, sizeof(*input));
	return 1;
}

static void build_default_profile(struct player_profile *profile, long index)
{
	memset(profile, 0, sizeof(*profile));
	profile->primary_color_index = 7 + index;
	ustrncpy(profile->player_name, L"default", MAXIMUM_PLAYER_PROFILE_NAME_LENGTH - 1);
}

static struct game_variant *build_game_variant_slayer(struct game_variant *variant)
{
	memset(variant, 0, sizeof(*variant));
	memset(variant->rules, 's', sizeof(variant->rules));
	return variant;
}

boolean saved_game_persist_replace_file(const char *path, const void *data, long size);
boolean saved_game_file_write_block(long profile_index, const void *block);
long create_enumerated_saved_game_file(word saved_game_file_type, short local_player_index, wchar_t *display_name);
long create_enumerated_saved_game_file_with_block(word saved_game_file_type, short local_player_index, wchar_t *display_name,
	const void *first_block);
boolean synchronize_metadata_display_name_with_profile_name(long profile_index, wchar_t *game_display_name);
boolean saved_game_persist_copy_file(const char *from_path, const char *to_path);
int halo_save_folder_holds_nothing(const char *directory);
static long create_enumerated_saved_game_file_locked(word saved_game_file_type, short local_player_index, wchar_t *display_name,
	const void *first_block);
static void enumerate_memory_units(void);
static void player_profile_write(long player_profile_index, struct player_profile *profile, struct player_input_profile *input);
static void playlist_profile_write(long playlist_profile_index, struct game_variant *variant);

/* (told to the player: test_saved_game_persist.py) */
static boolean save_failed;
static void saved_game_persist_note_failure(void) { save_failed = TRUE; }
/* PRODUCTION FUNCTIONS */

/* ---- the run */

static void put_file(const char *xbox_path, const void *data, size_t size)
{
	char path[1024];
	FILE *file;

	host_path_of(xbox_path, path, sizeof(path));
	file = fopen(path, "wb");
	assert(file && fwrite(data, 1, size, file) == size);
	fclose(file);
}

static void make_folders(const char *xbox_path)
{
	char path[1024], *slash;

	host_path_of(xbox_path, path, sizeof(path));
	for (slash = path + strlen(root) + 1; (slash = strchr(slash, '/')) != NULL; slash++)
	{
		*slash = 0;
		mkdir(path, 0755);
		*slash = '/';
	}
	mkdir(path, 0755);
}

/* a profile (with its campaign's saved game) and a game type as an earlier run left them, valid, and a default
   profile with input settings */
static void setup(void)
{
	struct player_profile_file_block profile = { 0 };
	byte variant[SAVED_GAME_FILE_BLOCK_SIZE] = { 0 };

	make_folders("u:\\UDATA\\old");
	make_folders("u:\\UDATA\\oldtype");
	put_file("u:\\UDATA\\old\\SaveMeta.xbx", "old", 3);
	put_file("u:\\UDATA\\oldtype\\SaveMeta.xbx", "oldtype", 7);
	make_folders("z:\\saved\\player_profiles\\default_profile");
	ustrncpy(profile.profile.player_name, L"old", MAXIMUM_PLAYER_PROFILE_NAME_LENGTH - 1);
	profile.profile.primary_color_index = 3;
	memset(profile.padding, 'i', 64);
	saved_game_file_generate_checksum(&profile.profile, sizeof(profile.profile), &profile.checksum);
	put_file("u:\\UDATA\\old\\blam.sav", &profile, sizeof(profile));
	put_file("u:\\UDATA\\old\\savegame.bin", "the campaign's saved game", 25);
	put_file("z:\\saved\\player_profiles\\default_profile\\00.sav", &profile, sizeof(profile));
	ustrncpy((wchar_t *)variant, L"oldtype", MAXIMUM_GAME_VARIANT_NAME_LENGTH - 1);
	memset(((struct game_variant *)variant)->rules, 'o', sizeof(((struct game_variant *)variant)->rules));
	saved_game_file_generate_checksum(variant, PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE,
		(XCALCSIG_SIGNATURE *)(variant + PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE));
	put_file("u:\\UDATA\\oldtype\\blam.lst", variant, sizeof(variant));
}

/* the profile as a build before the signature left it: the old checksum after its record */
static void setup_old_checksum(void)
{
	struct player_profile_file_block profile = { 0 };
	unsigned long crc;

	ustrncpy(profile.profile.player_name, L"old", MAXIMUM_PLAYER_PROFILE_NAME_LENGTH - 1);
	profile.profile.primary_color_index = 3;
	crc_new(&crc);
	crc_checksum_buffer(&crc, &profile.profile, sizeof(profile.profile));
	memcpy(&profile.checksum, &crc, sizeof(crc));
	put_file("u:\\UDATA\\old\\blam.sav", &profile, sizeof(profile));
}

/* whether the file is a whole block whose checksum is its own: what the game takes for a valid file */
static int valid(const char *path, word checksum_data_size)
{
	byte block[SAVED_GAME_FILE_BLOCK_SIZE + 1];
	XCALCSIG_SIGNATURE checksum;
	FILE *file = fopen(path, "rb");
	size_t size;

	if (!file)
		return 0;
	size = fread(block, 1, sizeof(block), file);
	fclose(file);
	if (size != SAVED_GAME_FILE_BLOCK_SIZE)
		return 0;
	saved_game_file_generate_checksum(block, checksum_data_size, &checksum);
	return !memcmp(&checksum, block + checksum_data_size, sizeof(checksum));
}

/* the mapfile as the launch's listing left it */
static void list_entries(void)
{
	strcpy(entries[0].path, "u:\\UDATA\\old\\blam.sav");
	ustrncpy(entries[0].display_name, L"old", MAX_GAMENAME - 1);
	entries[0].type = _saved_game_file_type_player_profile;
	strcpy(entries[1].path, "u:\\UDATA\\oldtype\\blam.lst");
	ustrncpy(entries[1].display_name, L"oldtype", MAX_GAMENAME - 1);
	entries[1].type = _saved_game_file_type_game_variant;
	entries[0].valid = entries[1].valid = TRUE;
	entry_count = 2;
}

/* the profile's settings screen saves: the record (name is the player's name in it) and the input settings */
static void write_profile(const wchar_t *name)
{
	struct player_profile profile = { 0 };
	struct player_input_profile input;

	ustrncpy(profile.player_name, name, MAXIMUM_PLAYER_PROFILE_NAME_LENGTH - 1);
	profile.primary_color_index = 5;
	memset(profile.single_player_map_flags, 0xf, sizeof(profile.single_player_map_flags));
	memset(&input, 'n', sizeof(input));
	player_profile_write(build_saved_game_file_index(_saved_game_file_type_player_profile, 0, 0, FALSE, TRUE), &profile, &input);
}

static void write_gametype(const wchar_t *name)
{
	struct game_variant variant;

	memset(&variant, 0, sizeof(variant));
	ustrncpy(variant.human_readable_game_description, name, MAXIMUM_GAME_VARIANT_NAME_LENGTH - 1);
	memset(variant.rules, 'n', sizeof(variant.rules));
	playlist_profile_write(build_saved_game_file_index(_saved_game_file_type_game_variant, 0, 1, FALSE, TRUE), &variant);
}

#ifdef SAVE_MODEL
#include "save_model_run.h"
#endif

int main(int argc, char **argv)
{
	const char *run;
	long result = 0;

#ifdef SAVE_MODEL
#ifdef SAVE_ATOMIC_HOST_WRITER
	fault_io = save_writer_posix_io;
	fault_io.open = model_io_open;
	fault_io.write_at = model_io_write_at;
	fault_io.full_sync = fault_io.sync_folder = model_io_sync;
	fault_io.close = model_io_close;
	fault_io.rename = model_io_rename;
	fault_io.remove = model_io_remove;
	save_writer_start(&fault_io, writer_log);
#endif
#ifdef SAVE_ATOMIC_HOST_WRITER
	if (argc == 4 && !strcmp(argv[2], "queued-checkpoint"))
		return queued_checkpoint(argv[1], argv[3]);
#endif
	return model(argv[1], argc > 2 ? argv[2] : NULL);
#endif
	assert(argc == 4 && strlen(argv[1]) < sizeof(root) - 64);
	strcpy(root, argv[1]);
	run = argv[2];
	if (strchr(argv[3], ':'))
	{
		static char kind[16];

		snprintf(kind, sizeof(kind), "%.*s", (int)(strchr(argv[3], ':') - argv[3]), argv[3]);
		fault_kind = kind;
		fault_step = atoi(strchr(argv[3], ':') + 1);
	}
	if (!strcmp(run, "setup"))
	{
		setup();
		return 0;
	}
	if (!strcmp(run, "setup_old_checksum"))
	{
		setup_old_checksum();
		return 0;
	}
	if (!strcmp(run, "valid_profile") || !strcmp(run, "valid_gametype"))
	{
		/* (argv[3] is the file here) */
		printf("valid=%d\n", valid(argv[3], !strcmp(run, "valid_profile") ? PLAYER_PROFILE_CHECKSUM_DATA_SIZE :
			PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE));
		return 0;
	}
#ifdef SAVE_ATOMIC_HOST_WRITER
	fault_io = save_writer_posix_io;
	fault_io.open = io_open;
	fault_io.write_at = io_write_at;
	fault_io.full_sync = io_full_sync;
	fault_io.sync_folder = io_sync_folder;
	fault_io.rename = io_rename;
	save_writer_start(&fault_io, writer_log);
	if (!strcmp(run, "clean"))
	{
		char session[1024];

		/* the next launch: what a run that ended early left in the session folder goes */
		host_path_of("z:\\", session, sizeof(session));
		save_writer_clean(NULL, session);
		return 0;
	}
#endif
	list_entries();
	if (!strcmp(run, "profile"))
		write_profile(L"old");
	else if (!strcmp(run, "gametype"))
		write_gametype(L"oldtype");
	/* a new name is a new folder: the files are copied into it and the old folder goes */
	else if (!strcmp(run, "rename_profile"))
		write_profile(L"renamed");
	else if (!strcmp(run, "rename_gametype"))
		write_gametype(L"renamedtype");
	else if (!strcmp(run, "new_profile"))
		result = player_profile_new(0, L"another");
	else if (!strcmp(run, "new_gametype"))
		result = playlist_profile_new(0, L"another");
	/* another thread holds the files' mutex (a rename on a write thread) and never lets go */
	else if (!strcmp(run, "new_profile_no_mutex"))
	{
		mutex_refused = 1;
		result = player_profile_new(0, L"another");
	}
	else if (!strcmp(run, "defaults"))
		player_profile_create_default_profiles_on_disk();
	/* a launch's listing: it checks every file, rewrites an old checksum, and says what it found */
	else if (!strcmp(run, "list"))
	{
		enumerate_memory_units();
		result = entry_count;
	}
	else if (!strcmp(run, "profile_no_mutex") || !strcmp(run, "gametype_no_mutex"))
	{
		mutex_refused = 1;
		if (!strcmp(run, "profile_no_mutex"))
			write_profile(L"old");
		else
			write_gametype(L"oldtype");
	}
	/* the write's thread cannot be made */
	else if (!strcmp(run, "profile_no_thread") || !strcmp(run, "gametype_no_thread"))
	{
		threads_fail = 1;
		if (!strcmp(run, "profile_no_thread"))
			write_profile(L"old");
		else
			write_gametype(L"oldtype");
	}
	else
		assert(!"a run this probe has");
	printf("steps=%d deletes=%d result=%ld pending=%d unguarded=%d told=%d\n", steps, deletes, result, pending,
		steps_without_mutex, save_failed);
	return 0;
}
