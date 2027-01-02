/* The cloud save rules (port/runtime/cloud_saves.c, unchanged) run as the app runs them, on three
   simulated devices that share one pretend iCloud, under random schedules with fixed seeds.

   A device is a folder, a clock, an iCloud sign-in, a network and the app's own life: launch (the
   launch pass, the questions, the game starting, perhaps before iCloud answered), play (the game
   writing profiles, saved games and game types, deleting and renaming them), passes while it runs
   and as it leaves, and its end, cleanly or at any call that changes a file or reaches the cloud.
   The cloud answers as port/ios/host/cloud_store_cloudkit.m maps CloudKit: a save conditional on
   the record's version, no network, a reply that is lost after the save was made, storage full,
   signed out, another account, the zone deleted by the player, a record missing from a listing.

   After every schedule the faults stop, every question is answered "carry on", the devices launch
   in turn until nothing moves, and the promises are checked:

     LOST      every version of a save the game ever wrote is still somewhere (a device, the cloud's
               current record, a set-aside copy), or a later version made from it is, unless the
               player deleted it, the system purged it, or it was the oldest of more than five copies
     RULE1     the engine replaces local bytes only when the cloud was given those bytes
     DELETE    the engine removes a local save only when the player deleted it, or a later version
               of it, on a device (or it had lost a conflict and is kept as a set-aside copy)
     MIX       every record given to the cloud, and every save left on a device, is one whole
               version the game wrote
     DIVERGE   once idle, the devices and the cloud hold the same saves, and every engine is idle
     STUCK     no engine waits for an answer that the app no longer asks for

   A failing schedule is shrunk to a short script and printed in the player's terms.

   A device may run the engine of an older release (released_cloud_saves) until it is updated: the two share one
   iCloud, and the promises hold for both, but for what two older ones do to each other when iCloud was begun
   again (OLDER, counted).

   Built by tools/cloud_saves_sim.py, with cloud_saves_sim_shim.h force-included into both engines. */
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <pthread.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>
#include "cloud_saves.h"
#include "save_writer.h"

/* the engine a device's app has: this source tree's, or the visr-v0.6.25 release's */
struct engine_calls
{
	struct cloud_engine *(*create)(const struct cloud_config *config, const struct cloud_store *store);
	void (*destroy)(struct cloud_engine *engine);
	enum cloud_state (*sync)(struct cloud_engine *engine, enum cloud_pass pass);
	enum cloud_state (*state)(const struct cloud_engine *engine);
	int (*notice)(const struct cloud_engine *engine, struct cloud_notice *notice);
	void (*notice_done)(struct cloud_engine *engine);
	void (*answer)(struct cloud_engine *engine, int carry_on);
	enum cloud_status (*restore_copy)(struct cloud_engine *engine, const char *unit);
	enum cloud_status (*delete_cloud)(struct cloud_engine *engine);
	void (*note_local_delete)(const char *state_path, const char *slot);
};
static const struct engine_calls current_engine = { cloud_engine_create, cloud_engine_destroy, cloud_engine_sync,
	cloud_engine_state, cloud_engine_notice, cloud_engine_notice_done, cloud_engine_answer, cloud_engine_restore_copy,
	cloud_engine_delete_cloud, cloud_note_local_delete };
#include "released_cloud_saves/names.h"
struct cloud_engine *cloud_engine_create(const struct cloud_config *config, const struct cloud_store *store);
void cloud_engine_destroy(struct cloud_engine *engine);
enum cloud_state cloud_engine_sync(struct cloud_engine *engine, enum cloud_pass pass);
enum cloud_state cloud_engine_state(const struct cloud_engine *engine);
int cloud_engine_notice(const struct cloud_engine *engine, struct cloud_notice *notice);
void cloud_engine_notice_done(struct cloud_engine *engine);
void cloud_engine_answer(struct cloud_engine *engine, int carry_on);
enum cloud_status cloud_engine_restore_copy(struct cloud_engine *engine, const char *unit);
enum cloud_status cloud_engine_delete_cloud(struct cloud_engine *engine);
void cloud_note_local_delete(const char *state_path, const char *slot);
void cloud_saves_set_save_io(const struct save_writer_io *io);
static const struct engine_calls released_engine = { cloud_engine_create, cloud_engine_destroy, cloud_engine_sync,
	cloud_engine_state, cloud_engine_notice, cloud_engine_notice_done, cloud_engine_answer, cloud_engine_restore_copy,
	cloud_engine_delete_cloud, cloud_note_local_delete };
static void (*const released_set_save_io)(const struct save_writer_io *io) = cloud_saves_set_save_io;
#undef cloud_saves_set_save_io
#undef cloud_meta_get

/* what a dismissed question answers */
#ifndef CLOUD_NO_ANSWER
#define CLOUD_NO_ANSWER (-1)
#endif
/* the save writer's moved-aside saved game, which an older engine takes for part of the profile */
#define ASIDE_FILE SAVED_GAME_FILE SAVE_WRITER_ASIDE_SUFFIX

enum { DEVICES = 3, SLOTS = 4, PROFILE_SLOTS = 3, ACCOUNTS = 2, STATE_SIZE = 2048, MAX_VERSIONS = 8192, MAX_STEPS = 200,
	MAX_RECORDS = 400 };

static const struct { const char *id, *name; int game_type; } slots[SLOTS] = {
	{ "A1A1A1A1A1A1", "Alpha", 0 }, { "B2B2B2B2B2B2", "Bravo", 0 }, { "C3C3C3C3C3C3", "Chief", 0 },
	{ "D4D4D4D4D4D4", "Rockets", 1 } };
static const char *const device_names[DEVICES] = { "iPhone", "Apple TV", "iPad" };
static const char *const level_maps[10] = { "a10", "a30", "a50", "b30", "b40", "c10", "c20", "c40", "d20", "d40" };

enum violation { V_NONE, V_LOST, V_RULE1, V_DELETE, V_MIX, V_DIVERGE, V_STUCK, V_SPURIOUS, V_OLDER, V_COUNT };
static const char *const violation_names[V_COUNT] = { "none", "LOST", "RULE1", "DELETE", "MIX", "DIVERGE", "STUCK", "SPURIOUS", "OLDER" };

/* ---------- random numbers: every draw comes from the schedule, so a schedule replays exactly */

static uint64_t mix64(uint64_t x)
{
	x += 0x9E3779B97F4A7C15ULL;
	x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
	x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
	return x ^ (x >> 31);
}

static uint64_t rng_next(uint64_t *state)
{
	*state += 0x9E3779B97F4A7C15ULL;
	return mix64(*state);
}

/* ---------- the schedule */

enum action { A_LAUNCH, A_LEVEL, A_CHECKPOINT, A_SETTING_CHANGE, A_GAME_TYPE, A_DELETE, A_RENAME, A_PASS, A_LEAVE, A_KILL,
	A_CLOCK, A_SKEW, A_NETWORK, A_ACCOUNT, A_QUOTA, A_USER_DELETES, A_ROW, A_PURGE, A_DISK, A_UPDATE, A_ASIDE,
	A_CUT_RENAME, A_COUNT };
static const int action_weights[A_COUNT] = { 14, 12, 8, 4, 3, 3, 2, 12, 8, 3, 6, 1, 3, 2, 1, 1, 2, 1, 1, 1, 1,
	0 /* A_CUT_RENAME: the written scenarios only, so a seed keeps its schedule */ };

/* an engine step's arg: who ends it where, what the cloud does meanwhile, what the player answers */
#define ARG_KILL(arg) (((arg) & 0xff) < 80 ? 1 + (long)(((arg) >> 8) & 63) : 0)
#define ARG_FAULTS(arg) ((int[]){ 0, 0, 24, 70 }[((arg) >> 14) & 3])
#define ARG_TIMEOUT(arg) ((((arg) >> 16) & 7) == 0 ? 1 + (int)(((arg) >> 19) & 7) : 0)
#define ARG_ANSWER(arg) ((int[]){ CLOUD_NO_ANSWER, 0, 1, 1 }[((arg) >> 22) & 3])
#define ARG_SWAP(arg) ((((arg) >> 24) & 3) == 0)
#define ARG_INTERLEAVE(arg) ((((arg) >> 26) & 3) != 1 ? 72 : 0)
#define ARG_HIGH(arg) (((arg) >> 28) & 15)
/* nobody ends it, the cloud answers, the wait is long enough, "carry on", "OK", nothing else happens meanwhile */
#define ARG_PLAIN (0xffu | 1u << 16 | 2u << 22 | 1u << 24 | 1u << 26)

struct step
{
	uint8_t action, device;
	uint32_t arg;
};

struct schedule
{
	uint64_t seed;
	int count;
	int mixed_layout;       /* the third device runs a build with another game state layout */
	int list_drop;          /* a listing may leave a record out (a per-record error the store drops) */
	int no_kills;           /* the kill sweep: only the one below */
	int sweep_step;         /* -1, or the step whose engine call ends at operation sweep_op */
	long sweep_op;
	int older;              /* bit per device: it runs the released engine until it is updated */
	uint8_t before[DEVICES]; /* what each device had from before the update that turned the setting on */
	struct step steps[MAX_STEPS];
};

/* ---------- the versions of saves the game wrote */

struct version
{
	int slot, saved_game, parent, levels, device;
	int deleted;        /* the player deleted it, or a later version of it */
	int forgotten;      /* the player or the system threw away its last copy (cloud data deleted, a purge, a sixth copy) */
	int uploaded;       /* the cloud was given these bytes at some time */
	int was_current;    /* as a unit's current record */
	uint64_t digest;
};

static struct version versions[MAX_VERSIONS];
static int version_count;
static int slot_deleted_at[SLOTS];   /* the newest version there was when the player last deleted the slot: 0, never */

/* ---------- the pretend cloud */

struct fake_record
{
	struct cloud_record record;
	uint8_t *payload;
	size_t size;
	int serial;
	int by_older;       /* the released engine wrote it */
	int aside_by;       /* a copy: the device that set it aside last (index + 1), and in which of its passes */
	long aside_pass;
	int asks;           /* ... for a conflict, and the player of that device was not told yet */
};

struct account
{
	struct fake_record records[MAX_RECORDS];
	int count, zone, wipes;
	int user_deleted;       /* deleted in the system's settings, and not made again yet */
	int reports_no_zone;    /* ... and the server says "no such zone", not "the user deleted it" */
	int full;
	long version;
};

static struct account accounts[ACCOUNTS];

/* ---------- the devices */

struct device
{
	int index;
	char root[400], save_root[440], state_path[480];
	struct cloud_engine *engine;
	const struct engine_calls *app;
	int running;            /* the app is */
	int game_started;
	int journal;            /* the host has a state path this run (deletes are noted) */
	int setting, flag_restore, flag_delete;
	int account;            /* -1 signed out */
	int online, disk_full;
	long long skew;
	uint32_t layout;
	int in_write, snap_body[SLOTS], snap_save[SLOTS], snap_aside[SLOTS];
	int pass_kind;          /* of the pass being made, -1 when none */
	int start_after, store_calls;
	int cut_rename, cut_from, cut_to, cut_body, cut_copy; /* a rename the app's end cut short: the slots, and the two bodies then */
	uint64_t rng;           /* the faults and interleavings of the engine call being made */
	uint64_t random_rng;    /* what the engine asks random bytes of: never the same twice */
	int fault_rate, interleave_rate;
	enum cloud_state last_state;
};

static struct device devices[DEVICES];
static int aside_count;
static struct schedule *schedule;
static long long global_clock;
static char sim_root[320];
static int verbose;

static enum violation violation;
static char violation_text[600];
static unsigned allow_mask;
static long allowed_counts[V_COUNT];
static long changes;        /* saves in the cloud and on the devices that moved */
static int settling;        /* the schedule is over: nothing goes wrong any more */
static int no_cloud_deletes; /* --no-cloud-deletes: the player never deletes the cloud's data */

static struct
{
	long schedules, engine_calls, kills, store_calls, conflicts, questions, downloads, removals, interleaved, lost_replies;
} stats;

static void trace(const char *format, ...) __attribute__((format(printf, 1, 2)));
static void trace(const char *format, ...)
{
	va_list arguments;

	if (!verbose)
		return;
	va_start(arguments, format);
	vprintf(format, arguments);
	va_end(arguments);
	putchar('\n');
}

static void violate(enum violation code, const char *format, ...) __attribute__((format(printf, 2, 3)));
static void violate(enum violation code, const char *format, ...)
{
	char text[500];
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(text, sizeof(text), format, arguments);
	va_end(arguments);
	trace("  !! %s: %s", violation_names[code], text);
	if (allow_mask & 1u << code)
	{
		allowed_counts[code]++;
		return;
	}
	if (violation)
		return;
	violation = code;
	snprintf(violation_text, sizeof(violation_text), "%s: %s", violation_names[code], text);
}

/* ---------- ending an app anywhere: the calls counted, and what a dead app held */

static jmp_buf kill_jump;
static int kill_armed, nested;
static long kill_countdown, op_count;
static struct device *cur;      /* the device whose engine (or game) is running */

static struct { void *pointer; int device; } held_memory[4096];
static int held_memory_count;
static struct { FILE *file; int device; } held_files[32];
static int held_file_count;
static struct { int fd, device; } held_fds[32];
static int held_fd_count;
static struct { DIR *dir; int device; } held_dirs[32];
static int held_dir_count;
/* locks an app holds: an ended app's process is gone, and its locks with it */
static struct { pthread_mutex_t *mutex; int device; } held_locks[8];
static int held_lock_count;

static void op_tick(void)
{
	if (!cur || nested)
		return;
	op_count++;
	if (kill_armed && --kill_countdown == 0)
	{
		kill_armed = 0;
		longjmp(kill_jump, 1);
	}
}

static long long device_clock(const struct device *device)
{
	return global_clock + device->skew;
}

static void set_time(const char *path, long long when)
{
	struct timeval times[2];

	times[0].tv_sec = times[1].tv_sec = (time_t)when;
	times[0].tv_usec = times[1].tv_usec = 0;
	utimes(path, times);
}

/* a file changed in a folder: the folder's time is the device's clock, as the file's is */
static void touch_parent(const char *path)
{
	char parent[600];
	char *slash;

	if (!cur)
		return;
	snprintf(parent, sizeof(parent), "%s", path);
	slash = strrchr(parent, '/');
	if (!slash)
		return;
	*slash = 0;
	set_time(parent, device_clock(cur));
}

static int held_device(void)
{
	return cur ? cur->index : -1;
}

static void memory_hold(void *pointer)
{
	if (!pointer)
		return;
	assert(held_memory_count < 4096);
	held_memory[held_memory_count].pointer = pointer;
	held_memory[held_memory_count++].device = held_device();
}

static void memory_release(void *pointer)
{
	int i;

	for (i = held_memory_count - 1; i >= 0; i--)
		if (held_memory[i].pointer == pointer)
		{
			held_memory[i] = held_memory[--held_memory_count];
			return;
		}
}

void *sim_malloc(size_t size) { void *pointer = malloc(size); memory_hold(pointer); return pointer; }
void *sim_calloc(size_t count, size_t size) { void *pointer = calloc(count, size); memory_hold(pointer); return pointer; }
char *sim_strdup(const char *text) { char *pointer = strdup(text); memory_hold(pointer); return pointer; }
void sim_free(void *pointer) { memory_release(pointer); free(pointer); }

void *sim_realloc(void *pointer, size_t size)
{
	void *moved = realloc(pointer, size);

	if (moved)
	{
		memory_release(pointer);
		memory_hold(moved);
	}
	return moved;
}

int sim_unlink(const char *path)
{
	int result;

	op_tick();
	result = unlink(path);
	if (result == 0)
	{
		touch_parent(path);
		if (strstr(path, "/UDATA/"))
			changes++;
	}
	return result;
}

int sim_rmdir(const char *path)
{
	op_tick();
	return rmdir(path);
}

int sim_rename(const char *from, const char *to)
{
	op_tick();
	return rename(from, to);
}

int sim_mkdir(const char *path, mode_t mode)
{
	int result;

	op_tick();
	result = mkdir(path, mode);
	if (result == 0 && cur)
		set_time(path, device_clock(cur));
	return result;
}

FILE *sim_fopen(const char *path, const char *mode)
{
	FILE *file;

	if (mode[0] != 'r')
	{
		op_tick();
		if (cur && cur->disk_full)
		{
			errno = ENOSPC;
			return NULL;
		}
	}
	file = fopen(path, mode);
	if (file)
	{
		assert(held_file_count < 32);
		held_files[held_file_count].file = file;
		held_files[held_file_count++].device = held_device();
	}
	return file;
}

int sim_fclose(FILE *file)
{
	int i;

	for (i = 0; i < held_file_count; i++)
		if (held_files[i].file == file)
		{
			held_files[i] = held_files[--held_file_count];
			break;
		}
	return fclose(file);
}

static void fd_hold(int fd)
{
	if (fd < 0)
		return;
	assert(held_fd_count < 32);
	held_fds[held_fd_count].fd = fd;
	held_fds[held_fd_count++].device = held_device();
}

int sim_mutex_lock(pthread_mutex_t *mutex)
{
	int status = pthread_mutex_lock(mutex);

	if (status == 0)
	{
		assert(held_lock_count < 8);
		held_locks[held_lock_count].mutex = mutex;
		held_locks[held_lock_count++].device = held_device();
	}
	return status;
}

int sim_mutex_unlock(pthread_mutex_t *mutex)
{
	int i;

	for (i = 0; i < held_lock_count; i++)
		if (held_locks[i].mutex == mutex)
		{
			held_locks[i] = held_locks[--held_lock_count];
			break;
		}
	return pthread_mutex_unlock(mutex);
}

static void fd_release(int fd)
{
	int i;

	for (i = 0; i < held_fd_count; i++)
		if (held_fds[i].fd == fd)
		{
			held_fds[i] = held_fds[--held_fd_count];
			return;
		}
}

int sim_open(const char *path, int flags, ...)
{
	int fd, mode = 0;

	if (flags & O_CREAT)
	{
		va_list arguments;

		va_start(arguments, flags);
		mode = va_arg(arguments, int);
		va_end(arguments);
	}
	if (flags & (O_WRONLY | O_RDWR | O_CREAT))
	{
		op_tick();
		if (cur && cur->disk_full)
		{
			errno = ENOSPC;
			return -1;
		}
	}
	fd = open(path, flags, mode);
	fd_hold(fd);
	return fd;
}

int sim_close(int fd)
{
	fd_release(fd);
	return close(fd);
}

DIR *sim_opendir(const char *path)
{
	DIR *dir = opendir(path);

	if (dir)
	{
		assert(held_dir_count < 32);
		held_dirs[held_dir_count].dir = dir;
		held_dirs[held_dir_count++].device = held_device();
	}
	return dir;
}

int sim_closedir(DIR *dir)
{
	int i;

	for (i = 0; i < held_dir_count; i++)
		if (held_dirs[i].dir == dir)
		{
			held_dirs[i] = held_dirs[--held_dir_count];
			break;
		}
	return closedir(dir);
}

int sim_fsync(int fd)
{
	(void)fd;
	op_tick();
	return 0;
}

ssize_t sim_write(int fd, const void *data, size_t size)
{
	op_tick();
	return write(fd, data, size);
}

/* the save writer's I/O (save_writer.h), each call that changes something a place the app can end */
static int io_open(void *context, const char *path, int create)
{
	int fd;

	if (create)
	{
		op_tick();
		if (cur && cur->disk_full)
		{
			errno = ENOSPC;
			return -1;
		}
	}
	fd = save_writer_posix_io.open(context, path, create);
	fd_hold(fd);
	return fd;
}

static int io_open_folder(void *context, const char *path)
{
	int fd = save_writer_posix_io.open_folder(context, path);

	fd_hold(fd);
	return fd;
}

static long long io_read_at(void *context, int file, void *data, size_t size, long long offset)
{
	return save_writer_posix_io.read_at(context, file, data, size, offset);
}

static int io_write_at(void *context, int file, const void *data, size_t size, long long offset)
{
	op_tick();
	if (cur && cur->disk_full)
	{
		errno = ENOSPC;
		return -1;
	}
	return save_writer_posix_io.write_at(context, file, data, size, offset);
}

static int io_full_sync(void *context, int file) { (void)context; (void)file; op_tick(); return 0; }
static int io_sync_folder(void *context, int folder) { (void)context; (void)folder; return 0; }

static int io_close(void *context, int file)
{
	fd_release(file);
	return save_writer_posix_io.close(context, file);
}

static int io_rename(void *context, const char *from, const char *to)
{
	int result;

	op_tick();
	result = save_writer_posix_io.rename(context, from, to);
	if (result == 0)
	{
		if (cur)
			set_time(to, device_clock(cur));
		touch_parent(to);
		changes++;
	}
	return result;
}

static int io_remove(void *context, const char *path)
{
	op_tick();
	return save_writer_posix_io.remove(context, path);
}

static long long io_size(void *context, const char *path)
{
	return save_writer_posix_io.size(context, path);
}

static const struct save_writer_io sim_io = { NULL, io_open, io_open_folder, io_read_at, io_write_at, io_full_sync,
	io_sync_folder, io_close, io_rename, io_remove, io_size };

/* ---------- files */

static uint64_t digest_of(const uint8_t *data, size_t size)
{
	uint64_t hash = 1469598103934665603ULL;
	size_t i;

	for (i = 0; i < size; i++)
		hash = (hash ^ data[i]) * 1099511628211ULL;
	return hash;
}

static uint32_t read_u32(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static void write_u32(uint8_t *p, uint32_t value) { p[0] = (uint8_t)value; p[1] = (uint8_t)(value >> 8); p[2] = (uint8_t)(value >> 16); p[3] = (uint8_t)(value >> 24); }

static int remove_entry(const char *path, const struct stat *st, int type, struct FTW *walk)
{
	(void)st; (void)type; (void)walk;
	return remove(path);
}

static void remove_tree(const char *path)
{
	nftw(path, remove_entry, 16, FTW_DEPTH | FTW_PHYS);
}

static void slot_path(const struct device *device, int slot, const char *name, char *path, size_t size)
{
	snprintf(path, size, "%s/u/UDATA/%s%s%s", device->save_root, slots[slot].id, name ? "/" : "", name ? name : "");
}

static const char *body_name(int slot)
{
	return slots[slot].game_type ? "blam.lst" : "blam.sav";
}

static size_t slot_meta(int slot, uint8_t *meta)
{
	size_t i, length = strlen(slots[slot].name);

	memset(meta, 0, 64);
	for (i = 0; i < length; i++)
		meta[i * 2] = (uint8_t)slots[slot].name[i];
	return length * 2;
}

/* a serial's version when the bytes are one the game wrote for that place; 0 when there is no file; -1 otherwise */
static int bytes_serial(const uint8_t *data, size_t size, int slot, int saved_game)
{
	uint32_t serial;

	if (size != (saved_game ? (size_t)STATE_SIZE : 512u))
		return -1;
	serial = read_u32(data + (saved_game ? 0x200 : 0x100));
	if (serial < 1 || serial > (uint32_t)version_count || versions[serial].saved_game != saved_game ||
		versions[serial].digest != digest_of(data, size))
		return -1;
	/* (a saved game may sit in another slot than it was made in only by the game's own rename, which makes a new one) */
	if (versions[serial].slot != slot)
		return -1;
	return (int)serial;
}

static int file_serial(const char *path, int slot, int saved_game)
{
	static uint8_t data[STATE_SIZE + 1];
	FILE *file = fopen(path, "rb");
	size_t size;

	if (!file)
		return 0;
	size = fread(data, 1, sizeof(data), file);
	fclose(file);
	return bytes_serial(data, size, slot, saved_game);
}

/* what the game would list in a slot: the profile's (or game type's) version and its saved game's */
static void local_units(const struct device *device, int slot, int *body, int *save)
{
	char path[600];
	uint8_t meta[64], found[65];
	size_t meta_size = slot_meta(slot, meta), size;
	FILE *file;

	*body = *save = 0;
	slot_path(device, slot, "SaveMeta.xbx", path, sizeof(path));
	file = fopen(path, "rb");
	if (!file)
		return;
	size = fread(found, 1, sizeof(found), file);
	fclose(file);
	if (size != meta_size || memcmp(found, meta, size))
	{
		*body = -1;
		return;
	}
	slot_path(device, slot, body_name(slot), path, sizeof(path));
	*body = file_serial(path, slot, 0);
	if (*body > 0)
	{
		slot_path(device, slot, "savegame.bin", path, sizeof(path));
		*save = file_serial(path, slot, 1);
	}
}

/* the number of the moved-aside saved game in a slot, 0 when there is none */
static int local_aside(const struct device *device, int slot)
{
	char path[600];
	uint8_t data[4] = { 0 };
	FILE *file;

	slot_path(device, slot, ASIDE_FILE, path, sizeof(path));
	file = fopen(path, "rb");
	if (!file)
		return 0;
	assert(fread(data, 1, sizeof(data), file) == sizeof(data));
	fclose(file);
	return (int)read_u32(data);
}

static void write_whole(const struct device *device, const char *path, const uint8_t *data, size_t size)
{
	char temp[640];
	FILE *file;

	snprintf(temp, sizeof(temp), "%s.game", path);
	file = fopen(temp, "wb");
	assert(file && fwrite(data, 1, size, file) == size);
	fclose(file);
	assert(rename(temp, path) == 0);
	set_time(path, device_clock(device));
}

/* ---------- coverage: which versions are still somewhere, themselves or in a later version */

static unsigned char present[MAX_VERSIONS], covered[MAX_VERSIONS];

static void compute_coverage(void)
{
	int d, s, a, i, v, p;

	memset(present, 0, (size_t)version_count + 1);
	memset(covered, 0, (size_t)version_count + 1);
	for (d = 0; d < DEVICES; d++)
		for (s = 0; s < SLOTS; s++)
		{
			int body, save;

			local_units(&devices[d], s, &body, &save);
			if (body > 0) present[body] = 1;
			if (save > 0) present[save] = 1;
		}
	for (a = 0; a < ACCOUNTS; a++)
		for (i = 0; i < accounts[a].count; i++)
			if (accounts[a].records[i].serial > 0)
				present[accounts[a].records[i].serial] = 1;
	for (v = 1; v <= version_count; v++)
		if (present[v])
			for (p = v; p > 0 && !covered[p]; p = versions[p].parent)
				covered[p] = 1;
}

/* The player or the system throws saves away on purpose (the cloud's data deleted, a purge, a sixth copy):
   coverage_before, then the destruction, then coverage_forget marks what only those copies kept. */
static unsigned char covered_before[MAX_VERSIONS];

static void coverage_before(void)
{
	compute_coverage();
	memcpy(covered_before, covered, (size_t)version_count + 1);
}

static void coverage_forget(void)
{
	int v;

	compute_coverage();
	for (v = 1; v <= version_count; v++)
		if (covered_before[v] && !covered[v])
			versions[v].forgotten = 1;
}

static int is_ancestor(int ancestor, int of)
{
	for (; of > 0; of = versions[of].parent)
		if (of == ancestor)
			return 1;
	return 0;
}

static void mark_deleted(int serial)
{
	for (; serial > 0; serial = versions[serial].parent)
		versions[serial].deleted = 1;
}

static const char *describe_version(int serial)
{
	static char text[4][160];
	static int turn;
	char *out = text[turn++ & 3];
	const struct version *version = &versions[serial];

	if (serial <= 0)
		return serial ? "(damaged)" : "(none)";
	if (version->saved_game)
		snprintf(out, 160, "v%d (%s's checkpoint on level %d, made on the %s)", serial, slots[version->slot].name,
			version->levels + 1, device_names[version->device]);
	else if (slots[version->slot].game_type)
		snprintf(out, 160, "v%d (game type %s, edited on the %s)", serial, slots[version->slot].name,
			device_names[version->device]);
	else
		snprintf(out, 160, "v%d (profile %s with %d levels finished, saved on the %s)", serial, slots[version->slot].name,
			version->levels, device_names[version->device]);
	return out;
}

/* ---------- the pretend cloud's store */

static struct fake_record *cloud_find(struct account *account, const char *name)
{
	int i;

	for (i = 0; i < account->count; i++)
		if (!strcmp(account->records[i].record.name, name))
			return &account->records[i];
	return NULL;
}

static int slot_of_unit(const char *unit, int *saved_game)
{
	int s;

	*saved_game = !strncmp(unit, "save-", 5);
	if (strncmp(unit, "slot-", 5) && !*saved_game)
		return -1;
	for (s = 0; s < SLOTS; s++)
		if (!strncmp(unit + 5, slots[s].id, 12))
			return s;
	return -1;
}

/* the version a payload holds, when it is exactly one whole version of the unit; else -1 */
static int payload_serial(const uint8_t *payload, size_t size, const char *unit, int *aside)
{
	uLongf raw_size;
	uint8_t *raw, meta[64];
	size_t used = 1, meta_size;
	int saved_game, slot = slot_of_unit(unit, &saved_game), i, serial = -1, has_meta = 0, files;

	*aside = 0;
	if (slot < 0 || size < 16 || memcmp(payload, "VISRSAV1", 8))
		return -1;
	raw_size = (uLongf)read_u32(payload + 8);
	raw = malloc(raw_size ? raw_size : 1);
	if (uncompress(raw, &raw_size, payload + 16, (uLong)(size - 16)) != Z_OK || raw_size < 1)
	{
		free(raw);
		return -1;
	}
	files = raw[0];
	meta_size = slot_meta(slot, meta);
	for (i = 0; i < files; i++)
	{
		char name[CLOUD_NAME_SIZE];
		size_t name_length = raw[used++], file_size;

		memcpy(name, raw + used, name_length); name[name_length] = 0; used += name_length;
		file_size = read_u32(raw + used); used += 8;
		if (saved_game ? !strcmp(name, "savegame.bin") : !strcmp(name, body_name(slot)))
			serial = bytes_serial(raw + used, file_size, slot, saved_game);
		else if (!saved_game && !strcmp(name, "SaveMeta.xbx"))
			has_meta = file_size == meta_size && !memcmp(raw + used, meta, meta_size);
		else if (!saved_game && !strcmp(name, ASIDE_FILE))
			*aside = (int)read_u32(raw + used);
		else
			serial = -2;
		used += file_size;
	}
	free(raw);
	if (files != (saved_game ? 1 : 2) + (*aside != 0) || (!saved_game && !has_meta) || serial < 1)
		return -1;
	return serial;
}

static void game_write_profile(struct device *device, int slot, int level_up);
static void game_checkpoint(struct device *device, int slot);
static long pass_serial;
static void run_pass(struct device *device, enum cloud_pass kind, long kill_at, uint32_t arg);

/* while one device talks to the cloud, the others (and its own game, when it runs) go on */
static void interleave(struct device *device)
{
	uint64_t draw;
	struct device *other;
	int slot, what;

	if (nested || !device->interleave_rate || (int)(rng_next(&device->rng) & 255) >= device->interleave_rate)
		return;
	draw = rng_next(&device->rng);
	other = &devices[draw % DEVICES];
	slot = (int)((draw >> 8) % PROFILE_SLOTS);
	what = (int)((draw >> 16) % 3);
	if (!other->running || !other->game_started || other->disk_full)
		return;
	if (other == device && device->pass_kind == CLOUD_PASS_LEAVING)
		return;
	stats.interleaved++;
	trace("      (meanwhile, on the %s:)", device_names[other->index]);
	{
		struct device *previous = cur;

		cur = NULL;
		if (what == 1)
			game_checkpoint(other, slot);
		else
			game_write_profile(other, slot, what == 0);
		cur = previous;
	}
	if (other != device && other->engine && (draw >> 20 & 3))
		run_pass(other, CLOUD_PASS_LEAVING, 0, ARG_PLAIN);
}

/* 0 to go on; else what the store answers */
static int store_begin(struct device *device, int needs_network, enum cloud_status *status)
{
	op_tick();
	stats.store_calls++;
	device->store_calls++;
	if (device->start_after && device->store_calls >= device->start_after && !device->game_started)
	{
		/* the wait before the game ran out: the game starts, and this pass may no longer change local saves */
		device->game_started = 1;
		trace("      (iCloud is slow: the game starts with the saves on the device)");
	}
	interleave(device);
	if (device->account < 0)
	{
		*status = CLOUD_NO_ACCOUNT;
		return 1;
	}
	if ((needs_network && !device->online) ||
		(device->fault_rate && (int)(rng_next(&device->rng) & 255) < device->fault_rate))
	{
		*status = CLOUD_RETRY;
		return 1;
	}
	return 0;
}

static enum cloud_status fake_account(void *context, char *identifier, size_t size)
{
	struct device *device = context;
	enum cloud_status status;

	if (store_begin(device, 0, &status))
		return status;
	snprintf(identifier, size, "person-%d", device->account);
	return CLOUD_OK;
}

static enum cloud_status zone_missing(const struct account *account)
{
	return account->user_deleted && !account->reports_no_zone ? CLOUD_ZONE_DELETED : CLOUD_NO_ZONE;
}

static enum cloud_status fake_list(void *context, struct cloud_record **records, int *count)
{
	struct device *device = context;
	struct account *account;
	enum cloud_status status;
	int i, drop = -1;

	if (store_begin(device, 1, &status))
		return status;
	account = &accounts[device->account];
	if (!account->zone)
		return zone_missing(account);
	if (schedule->list_drop && !settling && account->count && (rng_next(&device->rng) & 15) == 0)
		drop = (int)(rng_next(&device->rng) % (uint64_t)account->count);
	*records = malloc(sizeof(**records) * (size_t)(account->count + 1));
	*count = 0;
	for (i = 0; i < account->count; i++)
		if (i != drop)
			(*records)[(*count)++] = account->records[i].record;
	return CLOUD_OK;
}

static enum cloud_status fake_create_zone(void *context)
{
	struct device *device = context;
	enum cloud_status status;

	if (store_begin(device, 1, &status))
		return status;
	accounts[device->account].zone = 1;
	accounts[device->account].user_deleted = 0;
	changes++;
	return CLOUD_OK;
}

static enum cloud_status fake_fetch(void *context, const char *name, struct cloud_record *record, uint8_t **payload,
	size_t *size)
{
	struct device *device = context;
	struct account *account;
	struct fake_record *found;
	enum cloud_status status;

	if (store_begin(device, 1, &status))
		return status;
	account = &accounts[device->account];
	if (!account->zone)
		return zone_missing(account);
	found = cloud_find(account, name);
	if (!found)
		return CLOUD_NOT_FOUND;
	if (!found->payload)
		return CLOUD_RETRY;     /* (a record without its asset, as the store has it) */
	*record = found->record;
	*payload = malloc(found->size);
	memcpy(*payload, found->payload, found->size);
	*size = found->size;
	return CLOUD_OK;
}

static enum cloud_status fake_save(void *context, const struct cloud_record *record, const uint8_t *payload, size_t size,
	const char *expected_tag, char *new_tag, size_t tag_size)
{
	struct device *device = context;
	struct account *account;
	struct fake_record *found;
	enum cloud_status status;

	if (store_begin(device, 1, &status))
		return status;
	account = &accounts[device->account];
	if (!account->zone)
		return zone_missing(account);
	found = cloud_find(account, record->name);
	if (account->full && (payload || !found))
		return CLOUD_QUOTA;
	if (expected_tag[0] ? (!found || strcmp(found->record.tag, expected_tag)) : found != NULL)
		return CLOUD_CHANGED;
	if (!found)
	{
		assert(account->count < MAX_RECORDS);
		found = &account->records[account->count++];
		memset(found, 0, sizeof(*found));
	}
	if (payload)
	{
		int aside, serial = payload_serial(payload, size, record->unit, &aside);

		if (serial < 1)
			violate(V_MIX, "the %s gave iCloud a record %s that is not one whole save the game wrote",
				device_names[device->index], record->name);
		else
		{
			char reason[32];

			versions[serial].uploaded = 1;
			if (!record->copy)
				versions[serial].was_current = 1;
			if (record->copy && cloud_meta_get(record->meta, "reason", reason, sizeof(reason)) && !strcmp(reason, "conflict"))
			{
				/* a conflict between a version and one made from it is no conflict to the player */
				int saved_game, slot = slot_of_unit(record->unit, &saved_game), body, save, mine, other;
				const struct fake_record *current = cloud_find(account, record->unit);

				local_units(device, slot, &body, &save);
				mine = saved_game ? save : body;
				other = serial == mine ? (current ? current->serial : 0) : mine;
				if (other > 0 && (is_ancestor(serial, other) || is_ancestor(other, serial)))
					violate(V_SPURIOUS, "the %s set %s aside as a conflict with %s, which is the same save further along",
						device_names[device->index], describe_version(serial), describe_version(other));
			}
		}
		if (device->app == &current_engine && aside && !record->copy)
			violate(V_MIX, "the %s uploaded the save writer's moved-aside saved game %d with %s", device_names[device->index],
				aside, record->name);
		free(found->payload);
		found->payload = malloc(size);
		memcpy(found->payload, payload, size);
		found->size = size;
		found->serial = serial;
		found->by_older = device->app != &current_engine;
	}
	if (record->copy)
	{
		char reason[32];

		found->aside_by = device->app == &current_engine ? device->index + 1 : 0;
		found->aside_pass = pass_serial;
		if (cloud_meta_get(record->meta, "reason", reason, sizeof(reason)) && !strcmp(reason, "conflict") && payload)
			found->asks = found->aside_by;
	}
	found->record = *record;
	snprintf(found->record.tag, sizeof(found->record.tag), "v%ld", ++account->version);
	snprintf(new_tag, tag_size, "%s", found->record.tag);
	changes++;
	if (device->fault_rate && (int)(rng_next(&device->rng) & 255) < device->fault_rate / 3)
	{
		/* the save was made and its reply never came */
		stats.lost_replies++;
		return CLOUD_RETRY;
	}
	return CLOUD_OK;
}

static int set_aside_silently(const struct cloud_record *copy)
{
	char reason[32];

	return cloud_meta_get(copy->meta, "reason", reason, sizeof(reason)) && !strcmp(reason, "update");
}

static enum cloud_status fake_remove(void *context, const char *name)
{
	struct device *device = context;
	struct account *account;
	struct fake_record *found;
	enum cloud_status status;
	int copies = 0, by_kind, silent, i;

	if (store_begin(device, 1, &status))
		return status;
	account = &accounts[device->account];
	if (!account->zone)
		return zone_missing(account);
	found = cloud_find(account, name);
	if (!found)
		return CLOUD_NOT_FOUND;
	/* a copy beyond the five kept is the policy; fewer left behind is a loss the checks should see. The copies set aside
	   without a word count among themselves (an older release counts every kind together) */
	by_kind = device->app == &current_engine;
	silent = set_aside_silently(&found->record);
	for (i = 0; i < account->count; i++)
		copies += account->records[i].record.copy && !strcmp(account->records[i].record.unit, found->record.unit) &&
			(!by_kind || set_aside_silently(&account->records[i].record) == silent);
	/* (nor is it the policy to remove one this very pass set aside, or one the player has still to choose about) */
	if (copies > (by_kind && silent ? CLOUD_MAX_UPDATE_COPIES : CLOUD_MAX_COPIES) && !(device->app == &current_engine &&
		((found->aside_by == device->index + 1 && found->aside_pass == pass_serial) || found->asks)))
		coverage_before();
	else
		memset(covered_before, 0, sizeof(covered_before));
	free(found->payload);
	*found = account->records[--account->count];
	changes++;
	coverage_forget();
	return CLOUD_OK;
}

/* the player's own deletion of the cloud's data: what only the cloud held is gone by their choice */
static void account_wipe(struct account *account)
{
	int i;

	coverage_before();
	for (i = 0; i < account->count; i++)
		free(account->records[i].payload);
	account->count = 0;
	account->zone = 0;
	account->wipes++;
	coverage_forget();
	changes++;
}

static enum cloud_status fake_delete_zone(void *context)
{
	struct device *device = context;
	enum cloud_status status;

	if (store_begin(device, 1, &status))
		return status;
	account_wipe(&accounts[device->account]);
	return CLOUD_OK;
}

/* ---------- the device's side of the engine */

static long long device_now(void *context)
{
	return device_clock(context);
}

static void device_log(void *context, const char *line)
{
	const struct device *device = context;

	if (strstr(line, "downloaded ") || strstr(line, "restored "))
		stats.downloads++;
	if (strstr(line, "removed "))
		stats.removals++;
	trace("      %s engine: %s", device_names[device->index], line);
}

static void device_random(void *context, uint8_t *bytes, size_t size)
{
	struct device *device = context;
	size_t i;

	for (i = 0; i < size; i++)
		bytes[i] = (uint8_t)rng_next(&device->random_rng);
}

static int device_write_begin(void *context)
{
	struct device *device = context;
	int s;

	if (device->game_started || !device->setting)
		return 0;
	for (s = 0; s < SLOTS; s++)
	{
		local_units(device, s, &device->snap_body[s], &device->snap_save[s]);
		device->snap_aside[s] = local_aside(device, s);
	}
	device->in_write = 1;
	return 1;
}

/* a version that lost a conflict, itself or further along, is kept as a copy: it was superseded, not played since */
static int set_aside_since(const struct device *device, int serial)
{
	const struct account *account = &accounts[device->account < 0 ? 0 : device->account];
	int i;

	for (i = 0; i < account->count; i++)
		if (account->records[i].record.copy && account->records[i].serial > 0 && is_ancestor(serial, account->records[i].serial))
			return 1;
	return 0;
}

/* The released engine takes what another released one put into a zone begun again for a newer version. Nothing a newer
   build does can keep two of them apart, so this is counted, not failed; with a current build on either side it fails. */
static int older_among_themselves(const struct device *device, int after)
{
	struct account *account = &accounts[device->account < 0 ? 0 : device->account];
	int i;

	if (device->app == &current_engine || !account->wipes || after <= 0)
		return 0;
	for (i = 0; i < account->count; i++)
		if (!account->records[i].record.copy && account->records[i].serial == after)
			return account->records[i].by_older;
	return 0;
}

/* what the engine did to one unit between begin and end (or the app's end) */
static void check_replaced(const struct device *device, int before, int after)
{
	int v;

	if (before <= 0 || before == after)
		return;
	if (after < 0)
	{
		violate(V_MIX, "the %s's %s was left as a file that is not a save the game wrote", device_names[device->index],
			describe_version(before));
		return;
	}
	if (after > 0 && !versions[before].uploaded)
		violate(V_RULE1, "on the %s, %s was replaced by %s although iCloud was never given it",
			device_names[device->index], describe_version(before), describe_version(after));
	/* a version made after the slot was last deleted is one no deleting device knew: the deletion stops at it, and
	   the profile comes back; a set-aside copy does not make its removal right */
	if (after == 0 && !versions[before].deleted && slot_deleted_at[versions[before].slot] &&
		before > slot_deleted_at[versions[before].slot] && set_aside_since(device, before))
		violate(V_DELETE, "the %s removed %s, made after the player last deleted that profile: no device that deleted "
			"it knew this version, and it is only kept as a set-aside copy", device_names[device->index],
			describe_version(before));
	if (after == 0 && !versions[before].deleted && !set_aside_since(device, before))
		violate(V_DELETE, "the %s removed %s, although the player never deleted it or a later version of it, and no "
			"set-aside copy holds it or a later version", device_names[device->index], describe_version(before));
	compute_coverage();
	if (covered[before] || versions[before].deleted || versions[before].forgotten)
		return;
	if (older_among_themselves(device, after))
	{
		violate(V_OLDER, "on the %s, %s was replaced and is gone: two older apps, and an iCloud begun again",
			device_names[device->index], describe_version(before));
		for (v = 1; v <= version_count; v++)
			if (v == before || is_ancestor(v, before))
				versions[v].forgotten = 1;
	}
	else
		violate(V_LOST, "on the %s, %s was %s and no copy of it or of a later version is kept anywhere",
			device_names[device->index], describe_version(before), after ? "replaced" : "removed");
}

static void write_check(struct device *device)
{
	int s, body, save;

	for (s = 0; s < SLOTS; s++)
	{
		local_units(device, s, &body, &save);
		check_replaced(device, device->snap_body[s], body);
		check_replaced(device, device->snap_save[s], save);
		if (device->app == &current_engine && body > 0 && device->snap_aside[s] != local_aside(device, s))
			violate(V_LOST, "the %s's moved-aside saved game %d of %s was removed or replaced", device_names[device->index],
				device->snap_aside[s], slots[s].name);
	}
}

static void device_write_end(void *context)
{
	struct device *device = context;

	write_check(device);
	device->in_write = 0;
}

static const struct cloud_store fake_store_functions = { NULL, fake_account, fake_list, fake_create_zone, fake_fetch,
	fake_save, fake_remove, fake_delete_zone };

/* the app's end, at once: nothing it held in memory survives, what it wrote to files does */
static void app_dies(struct device *device)
{
	int i;

	for (i = held_file_count - 1; i >= 0; i--)
		if (held_files[i].device == device->index)
		{
			fpurge(held_files[i].file);
			fclose(held_files[i].file);
			held_files[i] = held_files[--held_file_count];
		}
	for (i = held_fd_count - 1; i >= 0; i--)
		if (held_fds[i].device == device->index)
		{
			close(held_fds[i].fd);
			held_fds[i] = held_fds[--held_fd_count];
		}
	for (i = held_lock_count - 1; i >= 0; i--)
		if (held_locks[i].device == device->index)
		{
			pthread_mutex_unlock(held_locks[i].mutex);
			held_locks[i] = held_locks[--held_lock_count];
		}
	for (i = held_dir_count - 1; i >= 0; i--)
		if (held_dirs[i].device == device->index)
		{
			closedir(held_dirs[i].dir);
			held_dirs[i] = held_dirs[--held_dir_count];
		}
	for (i = held_memory_count - 1; i >= 0; i--)
		if (held_memory[i].device == device->index)
		{
			free(held_memory[i].pointer);
			held_memory[i] = held_memory[--held_memory_count];
		}
	if (device->in_write)
		write_check(device);
	device->in_write = 0;
	device->engine = NULL;
	device->running = device->game_started = device->journal = 0;
	device->pass_kind = -1;
	device->start_after = 0;
}

static void engine_stop(struct device *device)
{
	struct device *previous = cur;

	if (!device->engine)
		return;
	cur = device;
	device->app->destroy(device->engine);
	cur = previous;
	device->engine = NULL;
}

static void app_exits(struct device *device)
{
	engine_stop(device);
	device->running = device->game_started = device->journal = 0;
}

/* Runs a piece of the app that uses the engine. kill_at: the app ends before its kill_at'th call that
   changes a file or reaches the cloud (0: it does not). Returns 0 when the app ended. */
static int engine_run(struct device *device, long kill_at, void (*piece)(struct device *device, uint32_t arg), uint32_t arg)
{
	struct device *volatile previous = cur;
	volatile int outer = cur != NULL;

	stats.engine_calls++;
	if (outer)
	{
		nested++;
		cur = device;
		piece(device, arg);
		cur = previous;
		nested--;
		return 1;
	}
	cur = device;
	kill_armed = kill_at > 0;
	kill_countdown = kill_at;
	if (setjmp(kill_jump) == 0)
	{
		piece(device, arg);
		kill_armed = 0;
		cur = NULL;
		return 1;
	}
	stats.kills++;
	trace("      (the app is ended here)");
	app_dies(device);
	cur = NULL;
	nested = 0;
	return 0;
}

static enum cloud_state do_sync(struct device *device, enum cloud_pass kind)
{
	pass_serial++;
	device->pass_kind = (int)kind;
	device->last_state = device->app->sync(device->engine, kind);
	device->pass_kind = -1;
	return device->last_state;
}

/* the player of this device said which version to keep: its copies of the unit may make room from now on */
static void conflict_answered(const struct device *device, const char *unit)
{
	int a, i;

	for (a = 0; a < ACCOUNTS; a++)
		for (i = 0; i < accounts[a].count; i++)
			if (accounts[a].records[i].asks == device->index + 1 && !strcmp(accounts[a].records[i].record.unit, unit))
				accounts[a].records[i].asks = 0;
}

/* host_cloud_saves.m's cloud_show_notices */
static void show_notices(struct device *device, uint32_t arg)
{
	int shown;

	for (shown = 0; shown < 8 && device->engine && device->setting; shown++)
	{
		struct cloud_notice notice;

		if (!device->app->notice(device->engine, &notice))
			return;
		switch (notice.kind)
		{
		case CLOUD_NOTICE_CONFLICT:
			stats.conflicts++;
			trace("      the %s says: %s was played on two devices; kept %s's (%d levels), set aside %s's (%d levels)",
				device_names[device->index], notice.unit, notice.kept.device, notice.kept.levels, notice.aside.device,
				notice.aside.levels);
			if (ARG_SWAP(arg))
			{
				trace("      the player chooses \"Use the other one\"");
				device->app->restore_copy(device->engine, notice.unit);
			}
			break;
		case CLOUD_NOTICE_ACCOUNT_CHANGED:
		case CLOUD_NOTICE_CLOUD_DELETED:
		{
			int answer = ARG_ANSWER(arg);

			stats.questions++;
			trace("      the %s asks: %s; the player %s", device_names[device->index],
				notice.kind == CLOUD_NOTICE_ACCOUNT_CHANGED ? "another iCloud account" : "the saves were deleted from iCloud",
				answer == CLOUD_NO_ANSWER ? "dismisses the question" : answer ? "chooses to carry on" : "turns iCloud saves off");
			if (answer == CLOUD_NO_ANSWER)
				break;
			device->app->answer(device->engine, answer);
			if (answer)
				do_sync(device, CLOUD_PASS_LAUNCH);
			else
			{
				device->setting = 0;
				engine_stop(device);
			}
			continue;
		}
		default:
			break;
		}
		if (notice.kind == CLOUD_NOTICE_CONFLICT)
			conflict_answered(device, notice.unit);
		device->app->notice_done(device->engine);
	}
}

/* host_cloud_saves_start and host_cloud_saves_before_game */
static void piece_launch(struct device *device, uint32_t arg)
{
	struct cloud_config config;
	struct cloud_store store = fake_store_functions;

	device->running = 1;
	device->game_started = 0;
	device->journal = 0;
	device->store_calls = 0;
	device->start_after = ARG_TIMEOUT(arg);
	if (!device->setting)
	{
		device->game_started = 1;
		return;
	}
	memset(&config, 0, sizeof(config));
	config.save_root = device->save_root;
	config.state_path = device->state_path;
	config.device = device_names[device->index];
	config.platform = "sim";
	config.app = "sim";
	config.image = device->layout == 0x11111111 ? "image-one" : "image-two";
	config.state_size = STATE_SIZE;
	config.saved_game_version = 1;
	config.context = device;
	config.now = device_now;
	config.log = device_log;
	config.local_write_begin = device_write_begin;
	config.local_write_end = device_write_end;
	config.random = device_random;
	store.context = device;
	device->engine = device->app->create(&config, &store);
	device->journal = 1;
	if (device->flag_delete)
	{
		device->flag_delete = device->flag_restore = 0;
		trace("      the Settings row \"Delete saves from iCloud\" acts");
		if (device->app->delete_cloud(device->engine) == CLOUD_OK)
		{
			device->setting = 0;
			engine_stop(device);
		}
	}
	else
	{
		if (device->flag_restore)
		{
			trace("      the Settings row \"Restore the last set-aside save\" acts");
			device->app->restore_copy(device->engine, NULL);
		}
		device->flag_restore = 0;
		do_sync(device, CLOUD_PASS_LAUNCH);
	}
	if (device->engine && !device->game_started)
		show_notices(device, arg);
	device->game_started = 1;
	device->start_after = 0;
}

static void piece_running(struct device *device, uint32_t arg) { (void)arg; do_sync(device, CLOUD_PASS_RUNNING); }
static void piece_leaving(struct device *device, uint32_t arg) { (void)arg; do_sync(device, CLOUD_PASS_LEAVING); }

static void set_faults(struct device *device, uint32_t arg)
{
	device->rng = mix64(arg ^ (uint64_t)device->index << 40 ^ schedule->seed);
	device->fault_rate = ARG_FAULTS(arg);
	device->interleave_rate = ARG_INTERLEAVE(arg);
}

static void run_pass(struct device *device, enum cloud_pass kind, long kill_at, uint32_t arg)
{
	uint64_t rng = device->rng;
	int fault_rate = device->fault_rate, interleave_rate = device->interleave_rate;

	if (!device->engine)
		return;
	set_faults(device, arg);
	engine_run(device, kill_at, kind == CLOUD_PASS_RUNNING ? piece_running : piece_leaving, arg);
	device->rng = rng;
	device->fault_rate = fault_rate;
	device->interleave_rate = interleave_rate;
}

static void finish_cut_rename(struct device *device);

static void launch(struct device *device, long kill_at, uint32_t arg)
{
	if (device->running)
		app_exits(device);
	set_faults(device, arg);
	engine_run(device, kill_at, piece_launch, arg);
	device->fault_rate = device->interleave_rate = 0;
	if (device->running && device->game_started)
		finish_cut_rename(device);
}

/* ---------- the game */

static int new_version(const struct device *device, int slot, int saved_game, int parent, int levels)
{
	struct version *version;

	assert(version_count + 1 < MAX_VERSIONS);
	version = &versions[++version_count];
	memset(version, 0, sizeof(*version));
	version->slot = slot;
	version->saved_game = saved_game;
	version->parent = parent > 0 ? parent : 0;
	version->levels = levels;
	version->device = device->index;
	return version_count;
}

static void make_slot(const struct device *device, int slot)
{
	char path[600];
	uint8_t meta[64];
	size_t meta_size = slot_meta(slot, meta);
	struct stat st;

	snprintf(path, sizeof(path), "%s/u", device->save_root); mkdir(path, 0755);
	snprintf(path, sizeof(path), "%s/u/UDATA", device->save_root); mkdir(path, 0755);
	slot_path(device, slot, NULL, path, sizeof(path)); mkdir(path, 0755);
	slot_path(device, slot, "SaveMeta.xbx", path, sizeof(path));
	if (stat(path, &st) != 0)
		write_whole(device, path, meta, meta_size);
}

static void touch_slot(const struct device *device, int slot)
{
	char path[600];

	slot_path(device, slot, NULL, path, sizeof(path));
	set_time(path, device_clock(device));
	changes++;
}

static int write_body(struct device *device, int slot, int parent, int levels)
{
	uint8_t body[512] = { 0 };
	char path[600];
	size_t i;
	int serial = new_version(device, slot, 0, parent, levels);

	for (i = 0; slots[slot].name[i]; i++)
		body[i * 2] = (uint8_t)slots[slot].name[i];
	if (!slots[slot].game_type)
		for (i = 0; i < (size_t)levels; i++)
			body[0x1c + i] = 0x2;
	body[0x28] = (uint8_t)serial;
	write_u32(body + 0x100, (uint32_t)serial);
	versions[serial].digest = digest_of(body, sizeof(body));
	make_slot(device, slot);
	slot_path(device, slot, body_name(slot), path, sizeof(path));
	write_whole(device, path, body, sizeof(body));
	touch_slot(device, slot);
	return serial;
}

static uint32_t crc_of(uint32_t crc, const uint8_t *data, size_t size)
{
	size_t i;
	int bit;

	for (i = 0; i < size; i++)
	{
		crc ^= data[i];
		for (bit = 0; bit < 8; bit++)
			crc = (crc & 1) ? (crc >> 1) ^ 0xEDB88320u : crc >> 1;
	}
	return crc;
}

static int write_saved_game(struct device *device, int slot, int parent, int level)
{
	uint8_t data[STATE_SIZE];
	char path[600];
	uint32_t crc;
	int serial = new_version(device, slot, 1, parent, level);

	memset(data, 0, sizeof(data));
	write_u32(data, device->layout);
	snprintf((char *)data + 4, 256, "levels\\%s\\%s", level_maps[level], level_maps[level]);
	snprintf((char *)data + 0x104, 32, "01.01.14.2342");
	data[0x124] = 1; data[0x126] = 1;
	write_u32(data + 0x200, (uint32_t)serial);
	data[sizeof(data) - 1] = 0x5a;
	crc = crc_of(0xFFFFFFFFu, data, sizeof(data));
	write_u32(data + 0x148, crc);
	versions[serial].digest = digest_of(data, sizeof(data));
	slot_path(device, slot, "savegame.bin", path, sizeof(path));
	write_whole(device, path, data, sizeof(data));
	touch_slot(device, slot);
	return serial;
}

/* finishes a level (level_up) or changes a setting; makes the profile when there is none */
static void game_write_profile(struct device *device, int slot, int level_up)
{
	int body, save, levels, serial;

	local_units(device, slot, &body, &save);
	if (body < 0)
		return;
	levels = (body ? versions[body].levels : 0) + (level_up && !slots[slot].game_type);
	if (levels > 10)
		levels = 10;
	serial = write_body(device, slot, body, levels);
	trace("    the %s's game saves %s", device_names[device->index], describe_version(serial));
}

static void game_checkpoint(struct device *device, int slot)
{
	int body, save, level, serial;

	local_units(device, slot, &body, &save);
	if (body <= 0 || save < 0 || slots[slot].game_type)
		return;
	level = versions[body].levels > 9 ? 9 : versions[body].levels;
	serial = write_saved_game(device, slot, save, level);
	trace("    the %s's game reaches a checkpoint: %s", device_names[device->index], describe_version(serial));
}

static void game_delete(struct device *device, int slot)
{
	char path[600];
	int body, save;

	local_units(device, slot, &body, &save);
	if (body <= 0)
		return;
	mark_deleted(body);
	mark_deleted(save);
	slot_deleted_at[slot] = version_count;
	slot_path(device, slot, NULL, path, sizeof(path));
	remove_tree(path);
	changes++;
	/* host_cloud_saves_directory_removed */
	if (device->journal)
		device->app->note_local_delete(device->state_path, slots[slot].id);
	trace("    the player deletes %s on the %s", slots[slot].name, device_names[device->index]);
}

/* the game's rename: the files go into the new name's folder, then the old folder is deleted */
static void game_rename(struct device *device, int from, int to)
{
	int body, save, to_body, to_save;

	local_units(device, from, &body, &save);
	local_units(device, to, &to_body, &to_save);
	if (from == to || body <= 0 || to_body != 0 || save < 0)
		return;
	trace("    the player renames %s to %s on the %s", slots[from].name, slots[to].name, device_names[device->index]);
	write_body(device, to, body, versions[body].levels);
	if (save > 0)
		write_saved_game(device, to, save, versions[save].levels);
	game_delete(device, from);
}

/* the same rename, and the app ends before the old folder is deleted (copied: after the last file was copied; else after
   the first). The old folder's file has the new name already. */
static void game_rename_cut_short(struct device *device, int from, int to, int copied)
{
	int body, save, to_body, to_save;

	local_units(device, from, &body, &save);
	local_units(device, to, &to_body, &to_save);
	if (from == to || body <= 0 || to_body != 0 || save < 0)
		return;
	trace("    the app ends while the player renames %s to %s on the %s", slots[from].name, slots[to].name, device_names[device->index]);
	device->cut_rename = 1;
	device->cut_from = from;
	device->cut_to = to;
	device->cut_body = write_body(device, from, body, versions[body].levels);
	device->cut_copy = write_body(device, to, device->cut_body, versions[body].levels);
	if (save > 0 && copied)
		write_saved_game(device, to, save, versions[save].levels);
	app_dies(device);
}

/* finish_rename_cut_short, in the first listing of the next launch, which comes after that launch's pass: the old folder
   goes when the new one has all of its files, else the new one when it has nothing of its own */
static void finish_cut_rename(struct device *device)
{
	int body, save, to_body, to_save;

	if (!device->cut_rename)
		return;
	device->cut_rename = 0;
	local_units(device, device->cut_from, &body, &save);
	local_units(device, device->cut_to, &to_body, &to_save);
	if (body != device->cut_body || to_body != device->cut_copy)
		return;
	game_delete(device, save <= 0 || to_save > 0 ? device->cut_from : device->cut_to);
}

/* tvOS empties the app's storage */
static void purge(struct device *device)
{
	char path[600];

	coverage_before();
	remove_tree(device->save_root);
	snprintf(path, sizeof(path), "%s/cloud-saves", device->root);
	remove_tree(path);
	mkdir(device->save_root, 0755);
	mkdir(path, 0755);
	coverage_forget();
	changes++;
}

/* ---------- one step */

static void describe_engine_arg(uint32_t arg, long kill_at, char *out, size_t size)
{
	int used = 0;

	out[0] = 0;
	if (kill_at)
		used += snprintf(out + used, size - (size_t)used, "; the app is ended at its %ld%s file or iCloud operation", kill_at,
			kill_at == 1 ? "st" : kill_at == 2 ? "nd" : kill_at == 3 ? "rd" : "th");
	if (ARG_FAULTS(arg))
		used += snprintf(out + used, size - (size_t)used, "; iCloud is flaky");
	if (ARG_INTERLEAVE(arg))
		used += snprintf(out + used, size - (size_t)used, "; other devices are busy meanwhile");
	(void)used;
}

static long step_kill(int index, uint32_t arg)
{
	if (schedule->sweep_step == index)
		return schedule->sweep_op;
	return schedule->no_kills ? 0 : ARG_KILL(arg);
}

static long step_ops[MAX_STEPS];

static void run_step(int index)
{
	const struct step *step = &schedule->steps[index];
	struct device *device = &devices[step->device % DEVICES];
	const char *name = device_names[device->index];
	uint32_t arg = step->arg;
	int slot = (int)(arg % PROFILE_SLOTS);
	int playing = device->running && device->game_started && !device->disk_full;
	long kill_at = step_kill(index, arg), ops = op_count;
	char detail[240];

	describe_engine_arg(arg, kill_at, detail, sizeof(detail));
	switch ((enum action)step->action)
	{
	case A_LAUNCH:
		trace("%3d %s: launch VISR%s%s%s", index, name, device->setting ? "" : " (iCloud saves off)",
			ARG_TIMEOUT(arg) ? "; iCloud is slow to answer" : "", detail);
		launch(device, kill_at, arg);
		break;
	case A_LEVEL:
		if (playing) { trace("%3d %s: finish a level", index, name); game_write_profile(device, slot, 1); }
		break;
	case A_SETTING_CHANGE:
		if (playing) { trace("%3d %s: change a control setting", index, name); game_write_profile(device, slot, 0); }
		break;
	case A_CHECKPOINT:
		if (playing) { trace("%3d %s: play to a checkpoint", index, name); game_checkpoint(device, slot); }
		break;
	case A_GAME_TYPE:
		if (playing) { trace("%3d %s: edit a game type", index, name); game_write_profile(device, SLOTS - 1, 0); }
		break;
	case A_DELETE:
		if (playing) { trace("%3d %s: delete a save", index, name); game_delete(device, (int)(arg % SLOTS)); }
		break;
	case A_RENAME:
		if (playing) { trace("%3d %s: rename a profile", index, name); game_rename(device, slot, (int)((arg >> 4) % PROFILE_SLOTS)); }
		break;
	case A_CUT_RENAME:
		if (playing)
		{
			trace("%3d %s: a rename is cut short", index, name);
			game_rename_cut_short(device, (int)((arg & 15) % PROFILE_SLOTS), (int)((arg >> 4 & 15) % PROFILE_SLOTS), (int)(arg >> 8 & 1));
		}
		break;
	case A_PASS:
		if (device->running && device->engine)
		{
			global_clock += (long long)(ARG_HIGH(arg) & 7) * 2;
			trace("%3d %s: keep playing %d s; VISR looks for saves to upload%s", index, name, (int)(ARG_HIGH(arg) & 7) * 2, detail);
			run_pass(device, CLOUD_PASS_RUNNING, kill_at, arg);
		}
		break;
	case A_LEAVE:
		if (device->running)
		{
			trace("%3d %s: leave VISR (Home)%s%s", index, name, ARG_HIGH(arg) & 1 ? "; the system ends it afterwards" : "", detail);
			run_pass(device, CLOUD_PASS_LEAVING, kill_at, arg);
			if (device->running && (ARG_HIGH(arg) & 1))
				app_exits(device);
		}
		break;
	case A_KILL:
		if (device->running) { trace("%3d %s: VISR is ended (swiped away, crash, out of power)", index, name); app_dies(device); }
		break;
	case A_CLOCK:
		global_clock += (long long[]){ 1, 5, 30, 400, 100000 }[arg % 5];
		trace("%3d time passes: %lld s", index, (long long[]){ 1, 5, 30, 400, 100000 }[arg % 5]);
		break;
	case A_SKEW:
		device->skew = (long long[]){ -90000, -3600, -5, 0, 5, 3600, 90000 }[arg % 7];
		trace("%3d %s: its clock is now %lld s off", index, name, device->skew);
		break;
	case A_NETWORK:
		device->online ^= 1;
		trace("%3d %s: %s", index, name, device->online ? "back online" : "goes offline");
		break;
	case A_ACCOUNT:
		device->account = (int[]){ -1, 0, 0, 1 }[arg % 4];
		trace("%3d %s: %s", index, name, device->account < 0 ? "signs out of iCloud" : device->account ?
			"signs in to another person's iCloud account" : "signs in to the player's iCloud account");
		break;
	case A_QUOTA:
		accounts[0].full ^= 1;
		trace("%3d the player's iCloud storage is %s", index, accounts[0].full ? "full" : "no longer full");
		break;
	case A_USER_DELETES:
	{
		struct account *account = &accounts[device->account > 0 ? device->account : 0];

		if (no_cloud_deletes)
			break;
		trace("%3d the player deletes VISR's data in the iCloud settings", index);
		account_wipe(account);
		account->user_deleted = 1;
		account->reports_no_zone = (int)(arg >> 8 & 1);
		break;
	}
	case A_ROW:
		switch (arg % 4)
		{
		case 0: if (no_cloud_deletes) break; device->flag_delete = 1; trace("%3d %s: Settings, \"Delete saves from iCloud\"", index, name); break;
		case 1: device->flag_restore = 1; trace("%3d %s: Settings, \"Restore the last set-aside save\"", index, name); break;
		case 2: device->setting = 0; engine_stop(device); trace("%3d %s: turn iCloud saves off", index, name); break;
		default: device->setting = 1; trace("%3d %s: turn iCloud saves on (acts at the next launch)", index, name); break;
		}
		break;
	case A_PURGE:
		if (!device->running) { trace("%3d %s: the system empties VISR's storage", index, name); purge(device); }
		break;
	case A_DISK:
		device->disk_full ^= 1;
		trace("%3d %s: its storage is %s", index, name, device->disk_full ? "full" : "no longer full");
		break;
	case A_UPDATE:
		if (device->app == &released_engine)
		{
			trace("%3d %s: VISR is updated", index, name);
			if (device->running)
				app_dies(device);
			device->app = &current_engine;
		}
		break;
	case A_ASIDE:
		if (playing)
		{
			int body, save;
			uint8_t data[64] = { 0 };
			char path[600];

			local_units(device, slot, &body, &save);
			if (body <= 0)
				break;
			write_u32(data, (uint32_t)++aside_count);
			slot_path(device, slot, ASIDE_FILE, path, sizeof(path));
			write_whole(device, path, data, sizeof(data));
			touch_slot(device, slot);
			trace("%3d %s: the save writer moves a saved game of another size aside (%d)", index, name, aside_count);
		}
		break;
	default:
		break;
	}
	step_ops[index] = op_count - ops;
}

/* ---------- a whole schedule */

static void world_reset(void)
{
	int a, d, i;

	for (i = 0; i < held_memory_count; i++)
		free(held_memory[i].pointer);
	held_memory_count = 0;
	assert(!held_file_count && !held_fd_count && !held_dir_count);
	for (a = 0; a < ACCOUNTS; a++)
	{
		for (i = 0; i < accounts[a].count; i++)
			free(accounts[a].records[i].payload);
		memset(&accounts[a], 0, sizeof(accounts[a]));
	}
	version_count = aside_count = 0;
	memset(slot_deleted_at, 0, sizeof(slot_deleted_at));
	violation = V_NONE;
	violation_text[0] = 0;
	global_clock = 1800000000LL;
	changes = 0;
	settling = 0;
	op_count = 0;
	cur = NULL;
	nested = 0;
	kill_armed = 0;
	remove_tree(sim_root);
	mkdir(sim_root, 0755);
	for (d = 0; d < DEVICES; d++)
	{
		struct device *device = &devices[d];
		char path[600];

		memset(device, 0, sizeof(*device));
		device->index = d;
		device->pass_kind = -1;
		device->setting = 1;
		device->app = schedule->older >> d & 1 ? &released_engine : &current_engine;
		device->online = 1;
		device->layout = d == 2 && schedule->mixed_layout ? 0x22222222 : 0x11111111;
		device->rng = mix64(schedule->seed + (uint64_t)d);
		device->random_rng = mix64(schedule->seed * 31 + (uint64_t)d + 7);
		snprintf(device->root, sizeof(device->root), "%s/d%d", sim_root, d);
		snprintf(device->save_root, sizeof(device->save_root), "%s/save", device->root);
		snprintf(device->state_path, sizeof(device->state_path), "%s/cloud-saves/state", device->root);
		mkdir(device->root, 0755);
		mkdir(device->save_root, 0755);
		snprintf(path, sizeof(path), "%s/cloud-saves", device->root);
		mkdir(path, 0755);
	}
}

/* what the devices held from before the update that turned the setting on: played separately, never synced */
static void before_the_update(void)
{
	int d, i;

	for (d = 0; d < DEVICES; d++)
	{
		struct device *device = &devices[d];
		int had = schedule->before[d];

		if (!(had & 1))
			continue;
		trace("    before the update, the %s was played with iCloud saves off:", device_names[d]);
		for (i = 0; i <= (had >> 2 & 3); i++)
			game_write_profile(device, 0, 1);
		if (had & 2)
			game_checkpoint(device, 0);
		if (had & 16)
			game_write_profile(device, 1, 1);
		global_clock += 50 + (had >> 5) * 1000;
	}
	global_clock += 100;
}

static void settle_and_check(void)
{
	int d, s, round, body[DEVICES][SLOTS], save[DEVICES][SLOTS], v;

	settling = 1;
	trace("--- the faults stop; every device is online, signed in, up to date, with iCloud saves on; each launches in turn");
	for (d = 0; d < DEVICES; d++)
	{
		struct device *device = &devices[d];

		if (device->running)
			app_exits(device);
		device->app = &current_engine;
		device->online = 1;
		device->disk_full = 0;
		device->account = 0;
		device->setting = 1;
		device->flag_delete = device->flag_restore = 0;
	}
	accounts[0].full = accounts[1].full = 0;
	for (round = 0; round < 12; round++)
	{
		long before = changes;

		for (d = 0; d < DEVICES; d++)
		{
			struct device *device = &devices[d];

			trace("  round %d, %s:", round + 1, device_names[d]);
			launch(device, 0, ARG_PLAIN);
			if (device->engine && (device->app->state(device->engine) == CLOUD_STATE_ACCOUNT_CHANGED ||
				device->app->state(device->engine) == CLOUD_STATE_CLOUD_DELETED))
			{
				struct cloud_notice notice;

				if (!device->app->notice(device->engine, &notice))
				{
					violate(V_STUCK, "the %s waits for an answer to \"%s\", and the app no longer asks: iCloud saves stay "
						"paused on it for good", device_names[d],
						device->app->state(device->engine) == CLOUD_STATE_ACCOUNT_CHANGED ? "another iCloud account" :
						"the saves were deleted from iCloud");
					/* (so that the other promises can still be checked: the answer the player was never asked for) */
					cur = device;
					device->app->answer(device->engine, 1);
					cur = NULL;
					launch(device, 0, ARG_PLAIN);
				}
			}
			global_clock += 30;
			run_pass(device, CLOUD_PASS_RUNNING, 0, ARG_PLAIN);
			run_pass(device, CLOUD_PASS_LEAVING, 0, ARG_PLAIN);
			app_exits(device);
		}
		for (d = 0; d < DEVICES && devices[d].last_state == CLOUD_STATE_IDLE; d++)
			;
		if (changes == before && d == DEVICES)
			break;
	}
	if (round == 12)
		violate(V_DIVERGE, "the saves were still moving, or an engine was not idle, after 12 rounds of launches with nothing going wrong");
	for (d = 0; d < DEVICES; d++)
	{
		if (devices[d].last_state != CLOUD_STATE_IDLE)
			violate(V_DIVERGE, "the %s ends in state %d, not idle", device_names[d], (int)devices[d].last_state);
		for (s = 0; s < SLOTS; s++)
		{
			local_units(&devices[d], s, &body[d][s], &save[d][s]);
			if (body[d][s] < 0 || save[d][s] < 0)
				violate(V_MIX, "the %s's %s ends as files that are not one save the game wrote", device_names[d], slots[s].name);
		}
	}
	for (s = 0; s < SLOTS; s++)
	{
		char unit[CLOUD_RECORD_NAME_SIZE], state[16];
		const struct fake_record *record;
		int live;

		for (d = 1; d < DEVICES; d++)
		{
			if (body[d][s] != body[0][s])
				violate(V_DIVERGE, "%s ends different on the %s and the %s: %s, %s", slots[s].name, device_names[0],
					device_names[d], describe_version(body[0][s]), describe_version(body[d][s]));
			else if (!schedule->mixed_layout && save[d][s] != save[0][s])
				violate(V_DIVERGE, "%s's checkpoint ends different on the %s and the %s: %s, %s", slots[s].name,
					device_names[0], device_names[d], describe_version(save[0][s]), describe_version(save[d][s]));
		}
		snprintf(unit, sizeof(unit), "slot-%s", slots[s].id);
		record = cloud_find(&accounts[0], unit);
		live = record && !(cloud_meta_get(record->record.meta, "state", state, sizeof(state)) && !strcmp(state, "deleted"));
		if ((body[0][s] > 0) != live || (live && record->serial != body[0][s]))
			violate(V_DIVERGE, "%s ends different on the devices and in iCloud: %s, %s", slots[s].name,
				describe_version(body[0][s]), live ? describe_version(record->serial) : "(none or deleted)");
	}
	compute_coverage();
	for (v = 1; v <= version_count; v++)
		if (!covered[v] && !versions[v].deleted && !versions[v].forgotten)
		{
			violate(V_LOST, "%s is nowhere at the end, on no device and not in iCloud, and neither is a later version of it",
				describe_version(v));
			break;
		}
}

static enum violation run_schedule(struct schedule *the_schedule)
{
	int i;

	schedule = the_schedule;
	world_reset();
	stats.schedules++;
	before_the_update();
	for (i = 0; i < schedule->count && !violation; i++)
		run_step(i);
	if (!violation)
		settle_and_check();
	for (i = 0; i < DEVICES; i++)
		if (devices[i].running || devices[i].engine)
			app_exits(&devices[i]);
	return violation;
}

/* --older MASK: which devices begin with the released engine; -1: some, in half of the schedules */
static int older_devices = -1;

static void make_schedule(struct schedule *out, uint64_t seed, int steps)
{
	uint64_t rng = mix64(seed * 0x2545F4914F6CDD1DULL + 1);
	int i, total = 0, a, d;

	memset(out, 0, sizeof(*out));
	out->seed = seed;
	out->count = steps;
	out->sweep_step = -1;
	out->mixed_layout = (rng_next(&rng) & 7) == 0;
	out->list_drop = (rng_next(&rng) & 7) == 0;
	out->older = older_devices < 0 ? (rng_next(&rng) & 1 ? (int)(rng_next(&rng) & 7) : 0) : older_devices;
	for (d = 0; d < DEVICES; d++)
		out->before[d] = (uint8_t)((rng_next(&rng) & 3) == 0 ? rng_next(&rng) | 1 : 0);
	for (a = 0; a < A_COUNT; a++)
		total += action_weights[a];
	for (i = 0; i < steps; i++)
	{
		int pick = (int)(rng_next(&rng) % (uint64_t)total);

		for (a = 0; pick >= action_weights[a]; a++)
			pick -= action_weights[a];
		out->steps[i].action = (uint8_t)a;
		out->steps[i].device = (uint8_t)(rng_next(&rng) % DEVICES);
		out->steps[i].arg = (uint32_t)rng_next(&rng);
	}
}

/* ---------- written scenarios: the shortest sequences for the classes of failure the random schedules found */

static void add_step(struct schedule *out, enum action action, int device, uint32_t arg)
{
	out->steps[out->count].action = (uint8_t)action;
	out->steps[out->count].device = (uint8_t)device;
	out->steps[out->count++].arg = arg;
}

enum { PHONE, TV, PAD, ALPHA = 0, BRAVO = 1, CHIEF = 2 };
#define ARG_THEN_EXIT (ARG_PLAIN | 1u << 28)
#define ARG_USE_OTHER (ARG_PLAIN & ~(3u << 24))
#define ARG_DISMISS (ARG_PLAIN & ~(3u << 22))
#define ARG_TURN_OFF ((ARG_PLAIN & ~(3u << 22)) | 1u << 22)

static const char *const scenario_names[] = { "reseed", "checkpoint-delete", "stuck-dismiss", "stuck-off-on", "cut-download",
	"cut-download-reseed", "older-reseed", "older-delete", "other-layout-delete", "full-delete", "full-delete-cut", "sixth-copy", "older-swap", "long-game",
	"cut-rename", "cut-rename-copying", NULL };

static int make_scenario(struct schedule *out, const char *name)
{
	int i;

	memset(out, 0, sizeof(*out));
	out->sweep_step = -1;
	out->no_kills = 1;
	if (!strcmp(name, "reseed") || !strcmp(name, "older-reseed"))
	{
		/* iCloud's data is deleted; a device that is behind uploads again; the device that was ahead is set back */
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		for (i = 0; i < 3; i++) add_step(out, A_LEVEL, TV, ALPHA);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		for (i = 0; i < 2; i++) add_step(out, A_LEVEL, TV, ALPHA);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		add_step(out, A_USER_DELETES, PHONE, 0);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		/* ... and the device that was ahead has the older app, which cannot know that iCloud began again */
		if (strcmp(name, "reseed"))
			out->older = 1 << TV;
	}
	else if (!strcmp(name, "cut-download"))
	{
		/* the iPad's app is ended in the middle of downloading the phone's version; then the phone's player takes the
		   Apple TV's version instead; the iPad must not send the phone's back over it. Run with the end at every
		   operation of that download (step CUT_STEP). */
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		add_step(out, A_LEVEL, TV, ALPHA);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_NETWORK, PHONE, 0);
		for (i = 0; i < 3; i++) add_step(out, A_LEVEL, PHONE, ALPHA);
		add_step(out, A_KILL, PHONE, 0);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		add_step(out, A_LEVEL, TV, ALPHA);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		add_step(out, A_LEAVE, PAD, ARG_THEN_EXIT);
		add_step(out, A_NETWORK, PHONE, 0);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		out->sweep_step = out->count;
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		add_step(out, A_ROW, PHONE, 1);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
	}
	else if (!strcmp(name, "cut-download-reseed"))
	{
		/* the iPad's app is ended in its first download, so the note of that download is all it holds; then iCloud's
		   data is deleted, the iPhone (offline until then) begins the zone again, and the emptied Apple TV uploads the
		   same profile, played anew. The iPad has the only one there is of the first version. Run with the end at every
		   operation of that download. */
		add_step(out, A_NETWORK, PHONE, 0);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEVEL, PHONE, CHIEF);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		add_step(out, A_LEVEL, TV, BRAVO);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		out->sweep_step = out->count;
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		add_step(out, A_KILL, PAD, 0);
		add_step(out, A_PURGE, TV, 0);
		add_step(out, A_USER_DELETES, PHONE, 0);
		add_step(out, A_NETWORK, PHONE, 0);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		add_step(out, A_LEVEL, TV, BRAVO);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
	}
	else if (!strcmp(name, "checkpoint-delete") || !strcmp(name, "older-delete"))
	{
		if (strcmp(name, "checkpoint-delete"))
			out->older = 1 << PHONE;     /* the older app passes the deletion on without a look at the checkpoint */
		/* a profile deleted on one device while offline; a checkpoint made on another before the deletion syncs */
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEVEL, PHONE, BRAVO);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		add_step(out, A_NETWORK, PHONE, 0);
		add_step(out, A_DELETE, PHONE, BRAVO);
		add_step(out, A_CHECKPOINT, TV, BRAVO);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		add_step(out, A_NETWORK, PHONE, 0);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
	}
	else if (!strcmp(name, "other-layout-delete"))
	{
		/* a profile deleted on a device whose build cannot load the checkpoint another device made: it saw the
		   checkpoint listed in iCloud and never held it */
		out->mixed_layout = 1;
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEVEL, PHONE, ALPHA);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		add_step(out, A_CHECKPOINT, PAD, ALPHA);
		add_step(out, A_CHECKPOINT, PHONE, ALPHA);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LEAVE, PAD, ARG_PLAIN);
		add_step(out, A_DELETE, PAD, ALPHA);
		add_step(out, A_LEAVE, PAD, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
	}
	else if (!strcmp(name, "full-delete"))
	{
		/* a profile deleted and played again while the device's storage is full: the engine cannot write down that it
		   took the deletion, and looks twice more, once in a new launch */
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEVEL, PHONE, BRAVO);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_DELETE, PHONE, BRAVO);
		add_step(out, A_LEVEL, PHONE, BRAVO);
		add_step(out, A_DISK, PHONE, 0);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_DISK, PHONE, 0);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
	}
	else if (!strcmp(name, "full-delete-cut"))
	{
		/* the same, but there is room again while the app runs, and the app is ended at every operation of the pass that
		   writes down that the deletion was taken: also between that and removing the note */
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEVEL, PHONE, BRAVO);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_DELETE, PHONE, BRAVO);
		add_step(out, A_LEVEL, PHONE, BRAVO);
		add_step(out, A_DISK, PHONE, 0);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_DISK, PHONE, 0);
		out->sweep_step = out->count;
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
	}
	else if (!strcmp(name, "older-swap"))
	{
		/* the Apple TV begins the zone, so the released engine on the other two cannot read what it writes. They played the
		   same profile, the Apple TV went on from the version that was kept, and then the player picks the other one on the
		   older device, which sends it over the Apple TV's and keeps no copy of what it could not read */
		out->older = 1 << PHONE | 1 << PAD;
		add_step(out, A_LAUNCH, TV, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		add_step(out, A_LEVEL, PAD, BRAVO);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEVEL, PHONE, BRAVO);
		add_step(out, A_LEAVE, PAD, ARG_THEN_EXIT);
		add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		add_step(out, A_LEVEL, TV, BRAVO);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PHONE, ARG_USE_OTHER);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
	}
	else if (!strcmp(name, "sixth-copy"))
	{
		/* five conflicts leave five copies; the sixth is set aside by a device whose clock was set back, and the Apple TV,
		   in step with that version, comes back last */
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		for (i = 0; i < 6; i++)
		{
			int behind = i == 5;

			if (behind)
				add_step(out, A_SKEW, PAD, 0);
			add_step(out, A_NETWORK, PAD, 0);
			add_step(out, A_LEVEL, PAD, ALPHA);
			if (behind)
				add_step(out, A_LEVEL, PAD, ALPHA);
			add_step(out, A_LEAVE, PAD, ARG_THEN_EXIT);
			add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
			add_step(out, A_LEVEL, PHONE, ALPHA);
			add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
			if (behind)
			{
				add_step(out, A_LAUNCH, TV, ARG_PLAIN);
				add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
			}
			add_step(out, A_NETWORK, PAD, 0);
			add_step(out, A_CLOCK, PHONE, 2);
			add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		}
		add_step(out, A_LEAVE, PAD, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
	}
	else if (!strcmp(name, "cut-rename") || !strcmp(name, "cut-rename-copying"))
	{
		/* the iPhone's app ends between a rename's copy and its delete; the next launch uploads both profiles, the iPad gets
		   them, and only then does the iPhone's note of the spare one's deletion arrive */
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEVEL, PHONE, ALPHA);
		add_step(out, A_CHECKPOINT, PHONE, ALPHA);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		add_step(out, A_LEAVE, PAD, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_CUT_RENAME, PHONE, ALPHA | BRAVO << 4 | (uint32_t)!strcmp(name, "cut-rename") << 8);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		add_step(out, A_LEAVE, PAD, ARG_THEN_EXIT);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
	}
	else if (!strcmp(name, "long-game"))
	{
		/* a game on the iPhone wins six conflicts before its player is back in the menus and sees the question; the Apple TV,
		   in step with the first version set aside, comes back afterward */
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		for (i = 0; i < 6; i++)
		{
			add_step(out, A_LAUNCH, PAD, ARG_PLAIN);
			add_step(out, A_LEVEL, PAD, ALPHA);
			add_step(out, A_LEAVE, PAD, ARG_THEN_EXIT);
			if (!i)
			{
				add_step(out, A_LAUNCH, TV, ARG_PLAIN);
				add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
			}
			add_step(out, A_LEVEL, PHONE, ALPHA);
			add_step(out, A_LEVEL, PHONE, ALPHA);
			add_step(out, A_LEAVE, PHONE, ARG_PLAIN);
			add_step(out, A_CLOCK, PHONE, 2);
		}
		add_step(out, A_LAUNCH, TV, ARG_PLAIN);
		add_step(out, A_LEAVE, TV, ARG_THEN_EXIT);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
	}
	else if (!strcmp(name, "stuck-dismiss") || !strcmp(name, "stuck-off-on"))
	{
		/* the question after iCloud's data was deleted is dismissed, or answered "off" and the setting turned on again */
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
		add_step(out, A_LEVEL, PHONE, ALPHA);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		add_step(out, A_USER_DELETES, PHONE, 0);
		add_step(out, A_LAUNCH, PHONE, strcmp(name, "stuck-dismiss") ? ARG_TURN_OFF : ARG_DISMISS);
		add_step(out, A_LEVEL, PHONE, ALPHA);
		add_step(out, A_LEAVE, PHONE, ARG_THEN_EXIT);
		if (strcmp(name, "stuck-dismiss"))
			add_step(out, A_ROW, PHONE, 3);
		add_step(out, A_LAUNCH, PHONE, ARG_PLAIN);
	}
	else
		return 0;
	return 1;
}

/* ---------- shrinking a failing schedule */

static int still_fails(struct schedule *candidate, enum violation code)
{
	int saved = verbose;
	enum violation found;

	verbose = 0;
	found = run_schedule(candidate);
	verbose = saved;
	return found == code;
}

static void shrink(struct schedule *failing, enum violation code)
{
	struct schedule candidate;
	int changed = 1, chunk, i, d;

	while (changed)
	{
		changed = 0;
		for (chunk = failing->count / 2; chunk >= 1; chunk /= 2)
			for (i = 0; i + chunk <= failing->count; )
			{
				candidate = *failing;
				memmove(candidate.steps + i, candidate.steps + i + chunk, sizeof(candidate.steps[0]) * (size_t)(candidate.count - i - chunk));
				candidate.count -= chunk;
				if (candidate.sweep_step >= i + chunk)
					candidate.sweep_step -= chunk;
				else if (candidate.sweep_step >= i)
				{
					i += chunk;
					continue;
				}
				if (still_fails(&candidate, code))
				{
					*failing = candidate;
					changed = 1;
				}
				else
					i += chunk;
			}
		for (i = 0; i < failing->count; i++)
		{
			static const uint32_t fields[] = { 0xffu, 3u << 14, 7u << 16, 3u << 22, 3u << 24, 3u << 26, 15u << 28 };
			unsigned f;

			if (failing->steps[i].action != A_LAUNCH && failing->steps[i].action != A_PASS && failing->steps[i].action != A_LEAVE)
				continue;
			for (f = 0; f < sizeof(fields) / sizeof(fields[0]); f++)
			{
				candidate = *failing;
				candidate.steps[i].arg = (candidate.steps[i].arg & ~fields[f]) | (ARG_PLAIN & fields[f]);
				if (candidate.steps[i].arg != failing->steps[i].arg && still_fails(&candidate, code))
				{
					*failing = candidate;
					changed = 1;
				}
			}
		}
		for (d = 0; d < DEVICES; d++)
			if (failing->before[d])
			{
				candidate = *failing;
				candidate.before[d] = 0;
				if (still_fails(&candidate, code))
				{
					*failing = candidate;
					changed = 1;
				}
			}
		for (d = 0; d < DEVICES; d++)
			if (failing->older >> d & 1)
			{
				candidate = *failing;
				candidate.older &= ~(1 << d);
				if (still_fails(&candidate, code))
				{
					*failing = candidate;
					changed = 1;
				}
			}
		if (failing->mixed_layout || failing->list_drop)
		{
			candidate = *failing;
			candidate.mixed_layout = candidate.list_drop = 0;
			if (still_fails(&candidate, code))
			{
				*failing = candidate;
				changed = 1;
			}
		}
	}
}

static void report_failure(struct schedule *failing, enum violation code, const char *mode, const char *out_folder)
{
	char path[700];
	FILE *file;

	printf("seed %llu: %s\n", (unsigned long long)failing->seed, violation_text);
	shrink(failing, code);
	printf("shrunk to %d steps:\n", failing->count);
	verbose = 1;
	run_schedule(failing);
	verbose = 0;
	printf("=> %s\n", violation_text);
	if (out_folder)
	{
		snprintf(path, sizeof(path), "%s/%s-%s-%llu.sched", out_folder, mode, violation_names[code],
			(unsigned long long)failing->seed);
		file = fopen(path, "wb");
		if (file)
		{
			fwrite(failing, sizeof(*failing), 1, file);
			fclose(file);
			printf("schedule saved: %s\n", path);
		}
	}
}

static double seconds_now(void)
{
	struct timespec now;

	clock_gettime(CLOCK_MONOTONIC, &now);
	return (double)now.tv_sec + (double)now.tv_nsec / 1e9;
}

static void usage(void)
{
	fprintf(stderr,
		"usage: cloud_saves_sim run SEED COUNT [options]     random schedules SEED..SEED+COUNT-1\n"
		"       cloud_saves_sim sweep SEED COUNT [options]   each schedule again with the app ended at every operation\n"
		"       cloud_saves_sim replay FILE                  a saved failing schedule, in the player's terms\n"
		"       cloud_saves_sim scenario NAME|all            a written scenario \n"
		"options: --steps N (default 60; sweep 24)  --seconds S (stop after)  --allow NAME[,NAME] (count, do not stop)\n"
		"         --tmp FOLDER  --out FOLDER (where failing schedules are saved)  --stop N (after N failures, default 1)\n"
		"         --older MASK (the devices that begin with the released engine; default: some, in half of the schedules)\n"
		"         --no-cloud-deletes (the player never deletes VISR's data from iCloud)  --strict-conflicts\n"
		"         -v (every step of every schedule)\n");
	exit(2);
}

int main(int argc, char **argv)
{
	static struct schedule one;
	const char *mode, *out_folder = NULL, *tmp = getenv("TMPDIR");
	uint64_t seed = 1, count = 1, done;
	int steps = 0, stop = 1, failures = 0, i, strict_conflicts = 0;
	double budget = 0, started = seconds_now();
	long sweeps = 0;

	if (argc < 3)
		usage();
	mode = argv[1];
	cloud_saves_set_save_io(&sim_io);
	released_set_save_io(&sim_io);
	for (i = (strcmp(mode, "replay") && strcmp(mode, "scenario") ? 4 : 3); i < argc; i++)
	{
		if (!strcmp(argv[i], "--steps") && i + 1 < argc) steps = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--seconds") && i + 1 < argc) budget = atof(argv[++i]);
		else if (!strcmp(argv[i], "--tmp") && i + 1 < argc) tmp = argv[++i];
		else if (!strcmp(argv[i], "--older") && i + 1 < argc) older_devices = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--out") && i + 1 < argc) out_folder = argv[++i];
		else if (!strcmp(argv[i], "--stop") && i + 1 < argc) stop = atoi(argv[++i]);
		else if (!strcmp(argv[i], "-v")) verbose = 1;
		else if (!strcmp(argv[i], "--strict-conflicts")) strict_conflicts = 1;
		else if (!strcmp(argv[i], "--no-cloud-deletes")) no_cloud_deletes = 1;
		else if (!strcmp(argv[i], "--allow") && i + 1 < argc)
		{
			char *list = argv[++i], *name;
			int v;

			for (name = strtok(list, ","); name; name = strtok(NULL, ","))
			{
				for (v = 1; v < V_COUNT && strcmp(name, violation_names[v]); v++)
					;
				if (v == V_COUNT)
					usage();
				allow_mask |= 1u << v;
			}
		}
		else
			usage();
	}
	/* (a conflict notice the player did not need is counted, never a failure, unless asked for) */
	if (!strict_conflicts)
		allow_mask |= 1u << V_SPURIOUS | 1u << V_OLDER;
	snprintf(sim_root, sizeof(sim_root), "%s/cloud-saves-sim-%d", tmp && tmp[0] ? tmp : "/tmp", (int)getpid());
	if (!strcmp(mode, "replay"))
	{
		FILE *file = fopen(argv[2], "rb");

		if (!file || fread(&one, sizeof(one), 1, file) != 1)
		{
			fprintf(stderr, "cannot read %s\n", argv[2]);
			return 2;
		}
		fclose(file);
		verbose = 1;
		run_schedule(&one);
		printf("=> %s\n", violation ? violation_text : "every promise held");
		remove_tree(sim_root);
		return violation ? 1 : 0;
	}
	if (!strcmp(mode, "scenario"))
	{
		int n, all = !strcmp(argv[2], "all");

		for (n = 0; scenario_names[n]; n++)
			if (all || !strcmp(argv[2], scenario_names[n]))
			{
				if (!make_scenario(&one, scenario_names[n]))
					usage();
				printf("scenario %s\n", scenario_names[n]);
				run_schedule(&one);
				if (one.sweep_step >= 0)
				{
					long op, ops = step_ops[one.sweep_step];

					for (op = 1; op <= ops && !violation; op++)
					{
						one.sweep_op = op;
						run_schedule(&one);
					}
				}
				printf("=> %s: %s\n", scenario_names[n], violation ? violation_text : "every promise held");
				failures += violation != V_NONE;
			}
		remove_tree(sim_root);
		return failures ? 1 : 0;
	}
	if (argc < 4)
		usage();
	seed = strtoull(argv[2], NULL, 10);
	count = strtoull(argv[3], NULL, 10);
	if (!steps)
		steps = strcmp(mode, "sweep") ? 60 : 24;
	if (steps > MAX_STEPS)
		steps = MAX_STEPS;
	for (done = 0; done < count && failures < stop; done++)
	{
		enum violation code;

		if (budget > 0 && seconds_now() - started > budget)
			break;
		make_schedule(&one, seed + done, steps);
		if (!strcmp(mode, "sweep"))
		{
			static long ops[MAX_STEPS];
			int step;
			long op;

			one.no_kills = 1;
			code = run_schedule(&one);
			memcpy(ops, step_ops, sizeof(ops));
			for (step = 0; step < one.count && !code; step++)
				for (op = 1; op <= ops[step] && !code; op++)
				{
					one.sweep_step = step;
					one.sweep_op = op;
					code = run_schedule(&one);
					sweeps++;
				}
		}
		else
			code = run_schedule(&one);
		if (code)
		{
			failures++;
			report_failure(&one, code, mode, out_folder);
		}
	}
	remove_tree(sim_root);
	printf("%s: %llu schedules from seed %llu (%d steps each)%s, %ld runs in all, %.1f s\n", mode, (unsigned long long)done,
		(unsigned long long)seed, steps, done < count && failures < stop ? " (time budget reached)" : "", stats.schedules,
		seconds_now() - started);
	printf("  engine calls %ld, apps ended mid-call %ld, iCloud calls %ld (lost replies %ld), interleaved actions %ld\n",
		stats.engine_calls, stats.kills, stats.store_calls, stats.lost_replies, stats.interleaved);
	printf("  conflict notices %ld, questions asked %ld, downloads and restores %ld, local removals %ld, kill sweeps %ld\n",
		stats.conflicts, stats.questions, stats.downloads, stats.removals, sweeps);
	for (i = 1; i < V_COUNT; i++)
		if (allowed_counts[i])
			printf("  allowed and counted: %s %ld\n", violation_names[i], allowed_counts[i]);
	printf("  failures: %d\n", failures);
	return failures ? 1 : 0;
}
