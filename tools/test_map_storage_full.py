"""A write that fails for lack of storage is an answer, not a broken promise.

A map is unpacked into one of six files before it is played. The game was made for a console whose disk had that room
set aside, so a write that failed there ended the program. On a phone the disk can simply be full. Bug class: an
ordinary I/O failure treated as impossible.

The real code of both cache files runs here on real files, with every write, every file creation, and every resize
failing in turn, and the callers' real functions run against a precache that says no.
"""
import random
import re
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
CACHE = "source/cache/cache_files_windows.c"
COPY = "source/cache/cache_files_decompress_windows.c"
ZLIB = ROOT / "port/third_party/zlib"
CSERIES = "source/cseries/cseries.h"

PRELUDE = r'''
#include <errno.h>
#include <fcntl.h>
#include <setjmp.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>
#include "zlib_prefixed.h"
typedef long long wide;
#define long int /* the guest's long is 4 bytes */
#undef FILE_BEGIN
typedef unsigned char boolean, byte;
typedef unsigned short word;
typedef float real;
typedef void *HANDLE, *LPVOID;
typedef unsigned int DWORD;
typedef int BOOL;
typedef struct { DWORD Internal, InternalHigh, Offset, OffsetHigh; HANDLE hEvent; } OVERLAPPED, *LPOVERLAPPED;
typedef struct { DWORD dwLowDateTime, dwHighDateTime; } FILETIME;
typedef struct { DWORD ticks; } SYSTEMTIME;
typedef union { struct { DWORD LowPart; int HighPart; } u; wide QuadPart; } LARGE_INTEGER;
typedef void (*LPOVERLAPPED_COMPLETION_ROUTINE)(DWORD, DWORD, LPOVERLAPPED);
typedef DWORD (*LPTHREAD_START_ROUTINE)(LPVOID);
#define CALLBACK
#define WINAPI
#define __stdcall
enum { FALSE, TRUE, NONE = -1, LONG_BITS = 32, LONG_BITS_BITS = 5 };
enum { ERROR_SUCCESS = 0, ERROR_FILE_NOT_FOUND = 2, ERROR_NOT_ENOUGH_MEMORY = 8, ERROR_HANDLE_EOF = 38,
	ERROR_DISK_FULL = 112, ERROR_ALREADY_EXISTS = 183, ERROR_IO_PENDING = 997, ERROR_NO_SYSTEM_RESOURCES = 1450,
	ERROR_INVALID_USER_BUFFER = 1784, WAIT_OBJECT_0 = 0, WAIT_IO_COMPLETION = 0xC0, WAIT_TIMEOUT = 258 };
enum { CREATE_ALWAYS = 2, OPEN_EXISTING = 3, OPEN_ALWAYS = 4, FILE_BEGIN = 0, FILE_SHARE_READ = 1,
	FILE_SHARE_WRITE = 2, PAGE_READONLY = 2, PAGE_READWRITE = 4, THREAD_PRIORITY_NORMAL = 0,
	THREAD_PRIORITY_HIGHEST = 2, THREAD_PRIORITY_ABOVE_NORMAL = 1, THREAD_PRIORITY_BELOW_NORMAL = -1,
	THREAD_PRIORITY_LOWEST = -2, THREAD_PRIORITY_IDLE = -15, THREAD_PRIORITY_TIME_CRITICAL = 15, CREATE_SUSPENDED = 4 };
#define GENERIC_READ 0x80000000u
#define GENERIC_WRITE 0x40000000u
#define FILE_FLAG_OVERLAPPED 0x40000000u
#define FILE_FLAG_NO_BUFFERING 0x20000000u
#define FILE_FLAG_RANDOM_ACCESS 0x10000000u
#define FILE_FLAG_SEQUENTIAL_SCAN 0x08000000u
#define INVALID_HANDLE_VALUE ((HANDLE)-1)
#define INVALID_SET_FILE_POINTER 0xFFFFFFFFu
#define INVALID_FILE_SIZE 0xFFFFFFFFu
#define INFINITE 0xFFFFFFFFu
#define _stricmp strcasecmp
#define csstrcpy strcpy
#define csstrcmp strcmp
#define csstrlen strlen
#define csmemset memset
#define csmemcpy memcpy
#define csprintf(out, ...) (sprintf(out, __VA_ARGS__), out)
#define match_malloc(file, line, size) calloc(1, size)
#define match_free(file, line, pointer) free(pointer)
#define match_assert(file, line, expr) do { if (!(expr)) halt(#expr); } while (0)
#define match_vassert(file, line, expr, string) do { if (!(expr)) halt(string); } while (0)
#define match_warn(file, line, expr) do { if (!(expr)) printf("warning: %s\n", #expr); } while (0)
#define match_vwarn(file, line, expr, string) do { if (!(expr)) printf("warning: %s\n", string); } while (0)
enum { _error_silent };
extern char temporary[256];
void halt(const char *why) __attribute__((noreturn));
void error(int, const char *, ...);
void platform_log(const char *, ...);
void display_error_damaged_media(void);
BOOL CloseHandle(HANDLE);
HANDLE CreateEvent(void *, BOOL, BOOL, const char *);
#define CreateEventA CreateEvent
HANDLE CreateFile(const char *, DWORD, DWORD, void *, DWORD, DWORD, HANDLE);
#define CreateFileA CreateFile
HANDLE CreateThread(void *, DWORD, LPTHREAD_START_ROUTINE, void *, DWORD, void *);
BOOL DeleteFileA(const char *);
DWORD GetFileSize(HANDLE, void *);
DWORD GetLastError(void);
void SetLastError(DWORD);
BOOL GetFileTime(HANDLE, void *, void *, void *);
BOOL SetFileTime(HANDLE, const void *, const void *, const void *);
long CompareFileTime(const FILETIME *, const FILETIME *);
void GetSystemTime(SYSTEMTIME *);
BOOL SystemTimeToFileTime(const SYSTEMTIME *, FILETIME *);
BOOL QueryPerformanceCounter(LARGE_INTEGER *);
BOOL QueryPerformanceFrequency(LARGE_INTEGER *);
BOOL ReadFile(HANDLE, void *, DWORD, void *, void *);
BOOL ReadFileEx(HANDLE, void *, DWORD, LPOVERLAPPED, LPOVERLAPPED_COMPLETION_ROUTINE);
BOOL WriteFileEx(HANDLE, const void *, DWORD, LPOVERLAPPED, LPOVERLAPPED_COMPLETION_ROUTINE);
BOOL SetEvent(HANDLE);
BOOL ResetEvent(HANDLE);
DWORD SetFilePointer(HANDLE, int, void *, DWORD);
BOOL SetEndOfFile(HANDLE);
BOOL SetThreadPriority(HANDLE, int);
void Sleep(DWORD);
DWORD SleepEx(DWORD, BOOL);
BOOL SwitchToThread(void);
DWORD WaitForSingleObject(HANDLE, DWORD);
DWORD WaitForSingleObjectEx(HANDLE, DWORD, BOOL);
void XPhysicalProtect(void *, DWORD, DWORD);
DWORD XGetLanguage(void);
void *texture_cache_steal_memory(long);
void texture_cache_return_memory(void);
void bink_playback_stop_for_map_change(void);
const char *cache_files_map_directory(void);
const char *tag_name_strip_path(const char *);
boolean custom_edition_level_name(const char *);
boolean custom_edition_cache_playable(const char *);
boolean custom_edition_cache_tags_loaded(void);
void custom_edition_cache_read(long, long, long, void *);
struct file_reference { char path[256]; int fd; };
struct cache_file_header;
struct D3DVertexBuffer { void *data[4]; };
struct D3DIndexBuffer { void *data[4]; };
typedef struct D3DVertexBuffer D3DVertexBuffer;
typedef struct D3DIndexBuffer D3DIndexBuffer;
enum { _permission_read_bit, _permission_write_bit };
enum { _scenario_type_solo, _scenario_type_multiplayer, _scenario_type_main_menu };
struct file_reference *file_reference_create_from_path(struct file_reference *, const char *, boolean);
boolean file_open(struct file_reference *, unsigned int);
boolean file_create(struct file_reference *);
boolean file_close(struct file_reference *);
boolean file_read(struct file_reference *, unsigned int, void *);
boolean file_write(struct file_reference *, unsigned int, const void *);
boolean cache_file_header_verify(void *, const char *, boolean);
/* PRODUCTION */
'''

# The console's calls on real files. An I/O is done when it is issued and its routine runs at the next alertable
# wait, as port/linux/src/xbox_files.c does it; the copy thread runs inside the SetEvent that starts it.
MACHINE = r'''
struct object { int fd; boolean event, signaled, manual; char path[300]; };
static struct { LPOVERLAPPED_COMPLETION_ROUTINE routine; LPOVERLAPPED overlapped; } queue[64];
static int queued, writes, resizes, creations, stolen;
int fail_write, fail_resize, fail_creation, damaged;
static DWORD last_error;
static struct object *newest_event, *start_event;
static LPTHREAD_START_ROUTINE copy_thread;
static void *copy_thread_argument;
static jmp_buf thread_left;
static boolean in_thread;
static const char *folder;
char temporary[256];

void halt(const char *why) { printf("halt: %s\n", why); fflush(stdout); exit(3); }
void error(int level, const char *format, ...) { (void)level; (void)format; }
void display_error_damaged_media(void) { damaged++; }
void bink_playback_stop_for_map_change(void) { }
const char *cache_files_map_directory(void) { return "d:\\maps\\"; }
const char *tag_name_strip_path(const char *name) { const char *end = strrchr(name, '\\'); return end ? end + 1 : name; }
boolean custom_edition_level_name(const char *name) { (void)name; return FALSE; }
boolean custom_edition_cache_playable(const char *name) { (void)name; return FALSE; }
boolean custom_edition_cache_tags_loaded(void) { return FALSE; }
void custom_edition_cache_read(long tag, long offset, long size, void *out) { (void)tag; (void)offset; (void)size; (void)out; }
DWORD XGetLanguage(void) { return 1; }
void XPhysicalProtect(void *memory, DWORD size, DWORD access) { (void)memory; (void)size; (void)access; }
void *texture_cache_steal_memory(long size) { stolen++; return calloc(1, size); } /* fake: counts what is owed */
void texture_cache_return_memory(void) { stolen--; }
/* fake: the header's marks only; cache_file_header_verify has its own tests */
boolean cache_file_header_verify(void *header, const char *name, boolean fatal)
{
	(void)name; (void)fatal;
	return *(DWORD *)header == 0x68656164 && *(DWORD *)((byte *)header + 0x7FC) == 0x666F6F74;
}

static void real_path(char *out, const char *path)
{
	char *c = out + sprintf(out, "%s/", folder);
	for (; *path; path++)
		if (*path != '\\') *c++ = *path == ':' ? '_' : *path;
	*c = 0;
}

DWORD GetLastError(void) { return last_error; }
void SetLastError(DWORD code) { last_error = code; }

HANDLE CreateEvent(void *security, BOOL manual, BOOL signaled, const char *name)
{
	struct object *event = calloc(1, sizeof *event);
	(void)security; (void)name;
	event->event = TRUE; event->manual = manual; event->signaled = signaled;
	if (!manual) newest_event = event;
	return event;
}

HANDLE CreateFile(const char *path, DWORD access, DWORD share, void *security, DWORD how, DWORD flags, HANDLE model)
{
	struct object *file = calloc(1, sizeof *file);
	struct stat info;
	boolean exists;
	(void)share; (void)security; (void)flags; (void)model;
	real_path(file->path, path);
	exists = stat(file->path, &info) == 0;
	if ((!exists && how == OPEN_EXISTING) || (!exists && ++creations == fail_creation))
	{
		last_error = how == OPEN_EXISTING ? ERROR_FILE_NOT_FOUND : ERROR_DISK_FULL;
		free(file);
		return INVALID_HANDLE_VALUE;
	}
	file->fd = open(file->path, (access & GENERIC_WRITE ? O_RDWR : O_RDONLY) | (how == OPEN_EXISTING ? 0 : O_CREAT) |
		(how == CREATE_ALWAYS ? O_TRUNC : 0), 0600);
	if (file->fd < 0) halt("the probe cannot open a file");
	last_error = exists ? ERROR_ALREADY_EXISTS : ERROR_SUCCESS;
	return file;
}

BOOL CloseHandle(HANDLE handle)
{
	struct object *object = handle;
	if (!object->event) close(object->fd);
	free(object);
	return TRUE;
}

BOOL DeleteFileA(const char *path) { char name[300]; real_path(name, path); return unlink(name) == 0; }
DWORD GetFileSize(HANDLE handle, void *high)
{
	struct stat info;
	(void)high;
	fstat(((struct object *)handle)->fd, &info);
	return (DWORD)info.st_size;
}
BOOL GetFileTime(HANDLE handle, void *created, void *read, void *written)
{
	void *out[] = {created, read, written};
	struct stat info;
	int i;
	fstat(((struct object *)handle)->fd, &info);
	for (i = 0; i < 3; i++)
		if (out[i]) { ((FILETIME *)out[i])->dwLowDateTime = (DWORD)info.st_mtime; ((FILETIME *)out[i])->dwHighDateTime = 0; }
	return TRUE;
}
BOOL SetFileTime(HANDLE file, const void *a, const void *b, const void *c) { (void)file; (void)a; (void)b; (void)c; return TRUE; }
long CompareFileTime(const FILETIME *a, const FILETIME *b)
{
	return a->dwLowDateTime < b->dwLowDateTime ? -1 : a->dwLowDateTime > b->dwLowDateTime;
}
void GetSystemTime(SYSTEMTIME *time) { time->ticks = 1; }
BOOL SystemTimeToFileTime(const SYSTEMTIME *time, FILETIME *out) { out->dwLowDateTime = time->ticks; out->dwHighDateTime = 0; return TRUE; }
BOOL QueryPerformanceCounter(LARGE_INTEGER *out) { static wide now; out->QuadPart = ++now; return TRUE; }
BOOL QueryPerformanceFrequency(LARGE_INTEGER *out) { out->QuadPart = 1000000; return TRUE; }

static BOOL issue(LPOVERLAPPED overlapped, LPOVERLAPPED_COMPLETION_ROUTINE routine, DWORD code, wide done)
{
	overlapped->Internal = code;
	overlapped->InternalHigh = done > 0 ? (DWORD)done : 0;
	queue[queued].routine = routine;
	queue[queued++].overlapped = overlapped;
	last_error = ERROR_SUCCESS;
	return TRUE;
}

BOOL ReadFileEx(HANDLE handle, void *buffer, DWORD count, LPOVERLAPPED overlapped, LPOVERLAPPED_COMPLETION_ROUTINE routine)
{
	wide done = pread(((struct object *)handle)->fd, buffer, count, overlapped->Offset);
	/* like the port's: a read of nothing, which the last buffers make, is no failure */
	return issue(overlapped, routine, done > 0 || !count ? ERROR_SUCCESS : ERROR_HANDLE_EOF, done);
}

BOOL WriteFileEx(HANDLE handle, const void *buffer, DWORD count, LPOVERLAPPED overlapped, LPOVERLAPPED_COMPLETION_ROUTINE routine)
{
	++writes;
	/* a full disk takes part of the write, and every later one fails too */
	if (fail_write && writes >= fail_write)
	{
		pwrite(((struct object *)handle)->fd, buffer, count / 2, overlapped->Offset);
		return issue(overlapped, routine, ERROR_DISK_FULL, 0);
	}
	return issue(overlapped, routine, ERROR_SUCCESS, pwrite(((struct object *)handle)->fd, buffer, count, overlapped->Offset));
}

BOOL ReadFile(HANDLE handle, void *buffer, DWORD count, void *done, void *overlapped)
{
	wide bytes = pread(((struct object *)handle)->fd, buffer, count, overlapped ? ((LPOVERLAPPED)overlapped)->Offset : 0);
	if (done) *(DWORD *)done = bytes > 0 ? (DWORD)bytes : 0;
	return bytes >= 0;
}

DWORD SetFilePointer(HANDLE handle, int distance, void *high, DWORD method)
{
	(void)high; (void)method;
	return (DWORD)lseek(((struct object *)handle)->fd, distance, SEEK_SET);
}
BOOL SetEndOfFile(HANDLE handle)
{
	int fd = ((struct object *)handle)->fd;
	if (++resizes == fail_resize) { last_error = ERROR_DISK_FULL; return FALSE; }
	return ftruncate(fd, lseek(fd, 0, SEEK_CUR)) == 0;
}

static boolean run_completions(void)
{
	int i, count = queued;
	struct { LPOVERLAPPED_COMPLETION_ROUTINE routine; LPOVERLAPPED overlapped; } now[64];
	memcpy(now, queue, sizeof now);
	queued = 0;
	for (i = 0; i < count; i++)
		now[i].routine(now[i].overlapped->Internal, now[i].overlapped->InternalHigh, now[i].overlapped);
	return count > 0;
}

HANDLE CreateThread(void *security, DWORD stack, LPTHREAD_START_ROUTINE routine, void *argument, DWORD flags, void *id)
{
	(void)security; (void)stack; (void)flags; (void)id;
	/* the copy thread is the last one made, and its start event the last that resets itself */
	copy_thread = routine; copy_thread_argument = argument; start_event = newest_event;
	return CreateEvent(NULL, TRUE, FALSE, NULL);
}
BOOL SetThreadPriority(HANDLE thread, int priority) { (void)thread; (void)priority; return TRUE; }
BOOL SwitchToThread(void) { return FALSE; }
void Sleep(DWORD time) { (void)time; }
DWORD SleepEx(DWORD time, BOOL alertable) { (void)time; return alertable && run_completions() ? WAIT_IO_COMPLETION : 0; }

BOOL SetEvent(HANDLE handle)
{
	struct object *event = handle;
	event->signaled = TRUE;
	if (event == start_event && !in_thread)
	{
		in_thread = TRUE;
		if (!setjmp(thread_left)) copy_thread(copy_thread_argument);
		in_thread = FALSE;
	}
	return TRUE;
}
BOOL ResetEvent(HANDLE handle) { ((struct object *)handle)->signaled = FALSE; return TRUE; }

DWORD WaitForSingleObjectEx(HANDLE handle, DWORD time, BOOL alertable)
{
	struct object *event = handle;
	if (alertable && run_completions()) return WAIT_IO_COMPLETION;
	if (!event->signaled)
	{
		if (time != INFINITE) return WAIT_TIMEOUT;
		if (event == start_event && in_thread) longjmp(thread_left, 1);
		halt("waits forever");
	}
	if (!event->manual) event->signaled = FALSE;
	return WAIT_OBJECT_0;
}
DWORD WaitForSingleObject(HANDLE handle, DWORD time) { return WaitForSingleObjectEx(handle, time, FALSE); }

struct file_reference *file_reference_create_from_path(struct file_reference *file, const char *path, boolean directory)
{
	(void)directory;
	real_path(file->path, path);
	return file;
}
boolean file_create(struct file_reference *file) { int fd = open(file->path, O_CREAT | O_RDWR, 0600); close(fd); return fd >= 0; }
boolean file_open(struct file_reference *file, unsigned int how) { (void)how; return (file->fd = open(file->path, O_RDWR)) >= 0; }
boolean file_close(struct file_reference *file) { return close(file->fd) == 0; }
boolean file_read(struct file_reference *file, unsigned int size, void *out) { return read(file->fd, out, size) == (int)size; }
boolean file_write(struct file_reference *file, unsigned int size, const void *in) { return write(file->fd, in, size) == (int)size; }

/* one map prepared as game_precache_new_map does it */
static boolean prepare(const char *name)
{
	real progress = 0;
	long status, turns = 0;
	if (cache_files_precache_map_loaded(name)) return TRUE;
	if (!cache_files_precache_map_begin(name, TRUE)) return FALSE;
	while (!(status = cache_files_precache_map_status(&progress)))
		if (++turns > 100) halt("the copy never answers");
	cache_files_precache_map_end();
	return status == _cached_map_file_success && cache_files_precache_map_loaded(name);
}

static void report(const char *when, boolean loaded)
{
	printf("%s loaded %d full %d busy %d owed %d damaged %d\n", when, loaded, cache_files_precache_storage_full(),
		cache_files_precache_in_progress(), stolen, damaged);
}

/* FOLDER KIND N NAME [again]: KIND's Nth call fails, at the start of the game when NAME is "start" */
int main(int count, char **arguments)
{
	int nth = atoi(arguments[3]);
	boolean at_start = !strcmp(arguments[4], "start");
	int *fail = !strcmp(arguments[2], "resize") ? &fail_resize : !strcmp(arguments[2], "creation") ? &fail_creation : &fail_write;
	folder = arguments[1];
	if (at_start) *fail = nth;
	cache_files_initialize();
	if (!at_start)
	{
		writes = resizes = creations = 0;
		*fail = nth;
		report("first", prepare(arguments[4]));
		printf("calls write %d resize %d creation %d\n", writes, resizes, creations);
	}
	fflush(stdout);
	if (count > 5) system(arguments[5]);
	*fail = 0;
	report("again", prepare(at_start ? "bloodgulch" : arguments[4]));
	return 0;
}
'''


def program_text(path, *cuts):
    """The file's own code: its includes are the prelude's, and its layout checks, which are for a
    4-byte pointer, accept any size."""
    text = probe_source.text(path)
    text = text[text.index("#include"):]
    for first, last in cuts:
        start = text.index(first)
        text = text[:start] + text[text.index(last, start):]
    text = re.sub(r"^#include.*$", "", text, flags=re.M)
    return text.replace("? 1 : -1];", "? 1 : 1];")


def prelude():
    macros = "\n".join(probe_source.macro(CSERIES, name) for name in (
        "FLAG", "TEST_FLAG", "SET_FLAG", "BIT_VECTOR_SIZE_IN_LONGS", "BIT_VECTOR_TEST_FLAG", "BIT_VECTOR_SET_FLAG"))
    headers = "\n".join(
        re.sub(r"^#(include|pragma).*$", "", probe_source.text(path), flags=re.M)
        for path in ("source/cache/cache_files_decompress_windows.h",))
    return PRELUDE.replace("/* PRODUCTION */", macros + "\n" + probe_source.enumeration(
        "source/cache/cache_files.h", "_cached_map_file_in_progress") + "\n" + probe_source.enumeration(
        "source/cache/cache_files.h", "_cache_file_read_failed") + "\n" + headers)


# The callers: the real functions, over a precache that has no room for the map or, with room, has it at once.
CALLERS = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef unsigned char boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(a) ((long)(sizeof(a) / sizeof(*(a))))
#define HALO_TEXT_MAP_STORAGE_FULL "storage full"
#define match_assert(file, line, expression) assert(expression)
#define match_vassert(file, line, expression, text) assert(expression)
#define csstrncpy strncpy
#define csstrcmp strcmp
enum { _error_silent, _game_connection_local = 0 };
/* PRODUCTION */

struct game_runtime_globals_prefix { boolean map_load_in_progress; real loading_progress; };
static struct game_runtime_globals_prefix runtime_globals, *game_globals = &runtime_globals;
struct game_options { char map_name[256]; short difficulty; };
static struct {
    boolean main_menu_scenario_loaded, defer_map_change, reset_map, revert_map, skip_cinematic, won_map, lost_map;
    boolean save_core, load_core, want_to_be_at_main_menu, saving_map;
    unsigned long map_change_load_timer, frame_start_milliseconds;
    short connection, switch_to_structure_bsp_index;
    char soloplayer_map_name[256];
} main_globals;
static short global_scenario_index = NONE, global_difficulty_level, player_spawn_count = 1;

static boolean room, copying, full, no_file;
static char ready[256], target[256];
static int begins, told, damaged, maps_loaded, levels_saved, maps_unloaded, screen_up;

/* fake: whether there is room is the case under test. no_file refuses at once, otherwise the copy fails later */
static boolean cache_files_precache_map_loaded(char const *name) { return !strcmp(ready, name); }
static boolean cache_files_precache_in_progress(void) { return copying; }
static boolean cache_files_precache_is_copying_map(char const *name) { return copying && !strcmp(target, name); }
static boolean cache_files_precache_storage_full(void) { return full; }
static boolean cache_files_precache_map_begin(char const *name, boolean copy)
{
    (void)copy;
    begins++;
    full = !room && no_file;
    if (full) return FALSE;
    copying = TRUE;
    strcpy(target, name);
    return TRUE;
}
static short cache_files_precache_map_status(real *progress)
{
    assert(copying);
    *progress = 1.0f;
    full = !room;
    if (room) strcpy(ready, target);
    return room ? _cached_map_file_success : _cached_map_file_failed;
}
static void cache_files_precache_map_end(void) { assert(copying); copying = FALSE; }
static void cache_files_precache_map_queue_end(void) {}
static void cache_files_precache_set_priority(boolean blocking) { (void)blocking; }
static boolean map_share_downloading(char const *name) { (void)name; return FALSE; }
static void display_error_damaged_media(void) { damaged++; }
static void display_error_string_when_main_menu_loaded(char const *text) { assert(!strcmp(text, "storage full")); told++; }
static void error(int level, char const *format, ...) { (void)level; (void)format; }

static void bink_playback_stop_for_map_change(void) {}
static void main_queue_map_name(char const *name) { (void)name; }
static void ui_widget_load_progress_widget(void) {}
static void progress_bar_begin(boolean playing) { (void)playing; }
static void progress_bar_end(void) {}
static void main_pregame_render(void) {}
static void main_rasterizer_throttle(void) {}
static void main_present_frame(void) {}
static void ui_widgets_close_all(void) {}
static void main_save_current_solo_map(char const *name) { (void)name; levels_saved++; }
static void player_ui_remember_player1_profile(boolean on) { (void)on; }
static boolean ui_main_menu_music_active(void) { return FALSE; }
static void main_screen_shell_begin_fade(int ms) { (void)ms; }
static void ui_widgets_inhibit_processing(boolean on) { (void)on; }
static void ui_widgets_set_fade_value(real value) { (void)value; }
static void ui_stop_main_menu_music(void) {}
static void main_menu_active(boolean on) { (void)on; }
static boolean game_in_progress(void) { return TRUE; }
static void game_options_new(struct game_options *options) { memset(options, 0, sizeof(*options)); }
static void halo_loading_screen_begin(char const *name) { (void)name; screen_up = 1; }
static void halo_loading_screen_cancel(void) { screen_up = 0; }
static void game_dispose_from_old_map(void) {}
static void game_unload(void) { maps_unloaded++; }
static void main_new_map(struct game_options *options) { assert(!strcmp(options->map_name, ready)); maps_loaded++; screen_up = 0; }
static void player_profile_save_last_level_played(short index) { (void)index; levels_saved++; }
/* FUNCTIONS */

int main(void)
{
    int call;
    char level[] = "levels\\b30\\b30";
    for (no_file = 0; no_file < 2; no_file++) {
        /* a level started from the menu or after the last one, with none of the old level's requests left over */
        room = FALSE;
        ready[0] = 0;
        told = maps_loaded = levels_saved = maps_unloaded = 0;
        strcpy(main_globals.soloplayer_map_name, level);
        main_globals.want_to_be_at_main_menu = FALSE;
        main_globals.won_map = main_globals.revert_map = main_globals.reset_map = main_globals.save_core = TRUE;
        main_change_map_name();
        assert(told == 1 && !maps_loaded && !levels_saved && maps_unloaded == 1 && !screen_up && !copying);
        assert(main_globals.want_to_be_at_main_menu);
        assert(!main_globals.won_map && !main_globals.revert_map && !main_globals.reset_map && !main_globals.save_core);
        assert(!game_globals->map_load_in_progress);

        /* room made: the same level loads */
        room = TRUE;
        main_globals.want_to_be_at_main_menu = FALSE;
        main_change_map_name();
        assert(told == 1 && maps_loaded == 1 && levels_saved == 2 && !main_globals.want_to_be_at_main_menu);

        /* a map prepared behind the menus or a lobby: no message, and not tried again at every frame */
        room = FALSE;
        ready[0] = 0;
        begins = 0;
        for (call = 0; call < 100; call++) assert(!cache_files_give_time_to_precache("bloodgulch"));
        assert(begins == 1 && told == 1 && !copying);
        /* another map is tried, and then the first one again */
        for (call = 0; call < 100; call++) assert(!cache_files_give_time_to_precache("sidewinder"));
        assert(begins == 2);
        room = TRUE;
        for (call = 0; call < 3; call++) cache_files_give_time_to_precache("bloodgulch");
        assert(begins == 3 && cache_files_give_time_to_precache("bloodgulch"));
        assert(!copying && !damaged);
    }
    puts("PASS");
    return 0;
}
'''


def map_file(name, scenario_type):
    """A packed map: its header as it is, and the rest squeezed. Big enough that it takes several writes."""
    # noise, which does not squeeze: the packed map takes several writes too
    body = random.Random(1).randbytes(0x900000 - 0x800)
    header = bytearray(0x800)
    header[0:4] = (0x68656164).to_bytes(4, "little")
    header[4:8] = (5).to_bytes(4, "little")
    header[8:12] = (0x900000).to_bytes(4, "little")
    header[0x20:0x20 + len(name)] = name.encode()
    header[0x40:0x40 + 15] = b"01.01.14.2342\0\0"
    header[0x60:0x62] = scenario_type.to_bytes(2, "little")
    header[0x7FC:0x800] = (0x666F6F74).to_bytes(4, "little")
    return bytes(header), body


@unittest.skipUnless(cc.available(), "needs a C compiler")
class PreparingAMapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.maps = {}
        for name, scenario_type in (("bloodgulch", 1), ("ui", 2)):
            header, body = map_file(name, scenario_type)
            cls.maps[name] = (header + zlib.compress(body, 1), header + body)
        (cls.scratch / "cache.c").write_text(prelude() + program_text(
            CACHE, ("void tags_header_register_vertex_and_index_buffers(", "void cache_files_dispose(")) + MACHINE)
        (cls.scratch / "copy.c").write_text(prelude() + program_text(COPY))
        cls.probe = cls.scratch / "probe"
        inflate = [ZLIB / f"{name}.c" for name in ("adler32", "crc32", "inffast", "inflate", "inftrees", "zutil")]
        # quiet: the game's own files and zlib are not this test's to tidy
        cc.build([cls.scratch / "cache.c", cls.scratch / "copy.c", *inflate], output=cls.probe, port_stubs=True,
                 includes=[ZLIB], defines=("Z_PREFIX",), quiet=True)

    def run_probe(self, kind, nth, name, between="true"):
        folder = tempfile.TemporaryDirectory(dir=self.scratch)
        self.addCleanup(folder.cleanup)
        folder = Path(folder.name)
        for map_name, (packed, _) in self.maps.items():
            (folder / f"d_maps{map_name}.map").write_bytes(packed)
        done = subprocess.run([self.probe, folder, kind, str(nth), name, between.format(folder=folder)],
                              capture_output=True, text=True, timeout=60, check=False)
        return folder, done

    def slots_holding(self, folder, name):
        # a slot keeps its full size, and the map is at the start of it
        return [path for path in folder.glob("z_cache*.map") if path.read_bytes().startswith(self.maps[name][1])]

    def test_a_map_is_unpacked(self):
        for name in self.maps:
            with self.subTest(name):
                folder, done = self.run_probe("write", 0, name)
                self.assertEqual(done.returncode, 0, done.stdout[-600:])
                self.assertIn("first loaded 1 full 0 busy 0 owed 0 damaged 0", done.stdout)
                self.assertEqual(len(self.slots_holding(folder, name)), 1)

    def test_every_failure_is_refused_and_the_next_try_loads(self):
        for name in self.maps:
            _, done = self.run_probe("write", 0, name)
            calls = dict(zip(("write", "resize", "creation"), map(int, re.search(
                r"write (\d+) resize (\d+) creation (\d+)", done.stdout).groups())))
            self.assertGreater(calls["write"], 3)
            for kind in calls:
                for nth in range(1, calls[kind] + 1):
                    with self.subTest(map=name, kind=kind, nth=nth):
                        folder, done = self.run_probe(kind, nth, name, "ls {folder} | sed s/^/after:/")
                        self.assertEqual(done.returncode, 0, done.stdout[-600:])
                        self.assertIn("first loaded 0 full 1 busy 0 owed 0 damaged 0", done.stdout)
                        self.assertIn("again loaded 1 full 0 busy 0 owed 0 damaged 0", done.stdout)
                        self.assertEqual(len(self.slots_holding(folder, name)), 1)

    def test_the_partial_file_gives_its_room_back(self):
        for nth in range(1, 5):
            with self.subTest(nth):
                _, done = self.run_probe("write", nth, "bloodgulch", "du -k {folder}/z_cache* | sed s/^/after:/")
                left = [int(size) for size in re.findall(r"after:(\d+)", done.stdout)]
                self.assertLess(sum(left), 100, done.stdout[-600:])

    def test_the_game_starts_on_a_full_disk(self):
        for kind in ("write", "resize", "creation"):
            for nth in range(1, 7):
                with self.subTest(kind=kind, nth=nth):
                    _, done = self.run_probe(kind, nth, "start")
                    self.assertEqual(done.returncode, 0, done.stdout[-600:])
                    self.assertIn("again loaded 1 full 0 busy 0 owed 0 damaged 0", done.stdout)

    def test_the_callers_go_back_to_the_menu(self):
        functions = "\n".join(probe_source.function(path, name) for path, name in (
            ("source/game/game.c", "game_precache_refused_storage_full"),
            ("source/game/game.c", "game_precache_new_map"),
            ("source/main/main.c", "main_goto_main_menu"),
            ("source/main/main.c", "main_change_map_name"),
            ("source/cache/cache_files.c", "cache_files_give_time_to_precache")))
        states = probe_source.enumeration("source/cache/cache_files.h", "_cached_map_file_in_progress")
        source, probe = self.scratch / "callers.c", self.scratch / "callers"
        source.write_text(CALLERS.replace("/* PRODUCTION */", states).replace("/* FUNCTIONS */", functions))
        cc.build([source], output=probe, port_stubs=True, relaxed=("unused-variable", "unused-function"))
        done = subprocess.run([probe], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual((done.returncode, done.stdout), (0, "PASS\n"), done.stderr[-600:])


if __name__ == "__main__":
    unittest.main()
