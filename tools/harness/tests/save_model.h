/* The model run of save_atomic.c (SAVE_MODEL): every operation on the player's files, with every single call that
   changes the disk failed, torn, met by a full disk, or the last one before the app or the power goes, and what the
   next launch then shows compared with what the player should still have. tools/test_save_model.py builds it, with
   the port's own save folder functions (port/linux/src/xbox_xapi.c) and the Apple TV's backup
   (port/runtime/defaults_backup.c) in place of save_atomic.c's short stand-ins for them.

   The model knows nothing of how a file is written. What the next launch lists is a set of lines, one per file:
   whose it is, which file, and its contents. With `before` and `after` the lines without the operation and after a
   clean one, whatever happens in between:
   - every line is in `before` or in `after`: nothing torn, nothing blank, nothing without its name;
   - all of `before` or all of `after` is there: nothing is lost on the way from one to the other (a rename leaves
     exactly the one or the other, never both);
   - an operation that did not say it failed left `after`, even when the power goes the moment it returns;
   - one that left `before` works when it is asked for again.
   A power cut keeps every rename and every new or removed name, in order (the file systems VISR runs on journal
   them), and the bytes of no file that was not synced. */

#include "defaults_backup.h"
#include "halo_saved_game_names.h"
#include <ftw.h>
#include <sys/mman.h>
#include <sys/wait.h>

enum { MODEL_STEPS = 256, MODEL_TEXT = 8192, MODEL_FILES = 64 };

static struct
{
	int steps, told;
	char is_write[MODEL_STEPS];
	char lines[MODEL_TEXT];
} *shared;

static void model_note_step(int is_write)
{
	if (shared && steps < MODEL_STEPS)
		shared->is_write[steps] = (char)is_write;
}

/* ---- files whose bytes a power cut takes */

static ino_t unsynced[MODEL_FILES];
static char created[1024];
static int unsynced_count;

static void note_synced(int file)
{
	struct stat status;
	int index;

	assert(fstat(file, &status) == 0);
	for (index = 0; index < unsynced_count; index++)
		if (unsynced[index] == status.st_ino)
			unsynced[index--] = unsynced[--unsynced_count];
}

static void note_written(int file)
{
	struct stat status;

	note_synced(file);
	assert(fstat(file, &status) == 0 && unsynced_count < MODEL_FILES);
	unsynced[unsynced_count++] = status.st_ino;
}

static int lose_file(const char *path, const struct stat *status, int type, struct FTW *where)
{
	int index;

	(void)where;
	for (index = 0; type == FTW_F && index < unsynced_count; index++)
		if (unsynced[index] == status->st_ino)
		{
			assert(truncate(path, 0) == 0);
			if (!strcmp(fault_kind, "zeros"))
				assert(truncate(path, status->st_size) == 0);
		}
	return 0;
}

static char case_folder[512];

static void model_power_cut(void) { nftw(case_folder, lose_file, 8, FTW_PHYS); }

/* ---- the calls that change the disk */

static int model_refused(int is_write)
{
	int action = step(is_write);

	errno = action == STEP_FAIL ? (is_write ? ENOSPC : EIO) : 0;
	return action == STEP_FAIL;
}

int model_open(const char *path, int flags, ...)
{
	int file;

	if ((flags & O_CREAT) && model_refused(0))
		return -1;
	file = open(path, flags, 0644);
	if (file >= 0 && (flags & O_CREAT))
	{
		note_synced(file);
		created[file] = 1;
	}
	return file;
}

ssize_t model_write(int file, const void *data, size_t size)
{
	int action = step(1);

	if (action == STEP_FAIL)
	{
		errno = ENOSPC;
		return -1;
	}
	note_written(file);
	if (action == STEP_TEAR)
	{
		(void)!write(file, data, size / TORN_PART);
		_exit(9);
	}
	return write(file, data, size);
}

/* (the bytes stay where they are: only what a power cut would take changes) */
int model_fsync(int file)
{
	struct stat status;

	if (model_refused(0))
		return -1;
	if (fstat(file, &status) == 0 && S_ISREG(status.st_mode))
		note_synced(file);
	return 0;
}

int model_close(int file)
{
	int refused = file >= 0 && created[file] && model_refused(0);

	if (file >= 0)
		created[file] = 0;
	return close(file) == 0 && !refused ? 0 : -1;
}

int model_rename(const char *from, const char *to) { return model_refused(0) ? -1 : rename(from, to); }
int model_link(const char *from, const char *to) { return model_refused(0) ? -1 : link(from, to); }
/* every delete fails, with nothing else at fault (queued_checkpoint) */
static int deletes_refused;
int model_unlink(const char *path)
{
	return access(path, F_OK) == 0 && (deletes_refused || model_refused(0)) ? -1 : unlink(path);
}
int model_mkdir(const char *path, mode_t mode) { return access(path, F_OK) != 0 && model_refused(0) ? -1 : mkdir(path, mode); }

/* (the desktop writer's own temporary file, beside its target) */
int model_mkstemp(char *template)
{
	int file = model_refused(0) ? -1 : writer_mkstemp(template);

	if (file >= 0)
		created[file] = 1;
	return file;
}

#ifdef SAVE_ATOMIC_HOST_WRITER
static int model_io_open(void *context, const char *path, int create)
{
	(void)context;
	return model_open(path, create ? O_RDWR | O_CREAT | O_TRUNC : O_RDONLY);
}
static int model_io_write_at(void *context, int file, const void *data, size_t size, long long offset)
{
	(void)context;
	return lseek(file, (off_t)offset, SEEK_SET) == (off_t)offset && model_write(file, data, size) == (ssize_t)size ? 0 : -1;
}
static int model_io_sync(void *context, int file) { (void)context; return model_fsync(file); }
static int model_io_close(void *context, int file) { (void)context; return model_close(file); }
static int model_io_rename(void *context, const char *from, const char *to) { (void)context; return model_rename(from, to); }
static int model_io_remove(void *context, const char *path) { (void)context; return model_unlink(path); }
#endif

/* ---- the system calls under the port's save folder functions */

struct platform_handle
{
	int type;
	void *data;
	void (*destroy)(struct platform_handle *handle);
	int file;
	DIR *folder;
	char path[1024];
};
enum { _platform_handle_other, _platform_handle_find, _platform_handle_file };

static DWORD last_error;
static DWORD GetLastError(void) { return last_error; }
static void SetLastError(DWORD error_code) { last_error = error_code; }
static BOOL model_done(int result)
{
	last_error = result == 0 ? 0 : errno == ENOENT ? ERROR_FILE_NOT_FOUND : 5;
	return result == 0;
}

static struct platform_handle *platform_handle_new(int type, void *data, void (*destroy)(struct platform_handle *))
{
	struct platform_handle *handle = calloc(1, sizeof(*handle));

	assert(handle);
	handle->type = type;
	handle->data = data;
	handle->destroy = destroy;
	handle->file = -1;
	return handle;
}
static struct platform_handle *platform_handle_get(HANDLE handle, int type)
{
	return handle != INVALID_HANDLE_VALUE && ((struct platform_handle *)handle)->type == type ? handle : NULL;
}

static DWORD GetFileAttributesA(const char *xbox_path)
{
	char path[1024];
	struct stat status;

	host_path_of(xbox_path, path, sizeof(path));
	return !model_done(stat(path, &status)) ? (DWORD)-1 : S_ISDIR(status.st_mode) ? FILE_ATTRIBUTE_DIRECTORY : 0;
}
static BOOL CreateDirectoryA(const char *xbox_path, void *security)
{
	char path[1024];

	(void)security;
	host_path_of(xbox_path, path, sizeof(path));
	return model_done(model_mkdir(path, 0755));
}
static BOOL RemoveDirectoryA(const char *xbox_path)
{
	char path[1024];

	host_path_of(xbox_path, path, sizeof(path));
	return model_done(model_refused(0) ? -1 : rmdir(path));
}
static BOOL DeleteFileA(const char *xbox_path)
{
	char path[1024];

	host_path_of(xbox_path, path, sizeof(path));
	return model_done(model_unlink(path));
}
#define MOVEFILE_REPLACE_EXISTING 1
static BOOL MoveFileExA(const char *from, const char *to, DWORD flags)
{
	char from_path[1024], to_path[1024];

	host_path_of(from, from_path, sizeof(from_path));
	host_path_of(to, to_path, sizeof(to_path));
	errno = EEXIST;
	return model_done(!(flags & MOVEFILE_REPLACE_EXISTING) && access(to_path, F_OK) == 0 ? -1 : model_rename(from_path, to_path));
}
#define MoveFileA(from, to) MoveFileExA(from, to, 0)
static HANDLE CreateFileA(const char *xbox_path, int access_wanted, int share, void *security, int disposition, int flags,
	void *template_file)
{
	struct platform_handle *handle;
	char path[1024];
	int file;

	(void)share; (void)security; (void)disposition; (void)flags; (void)template_file;
	host_path_of(xbox_path, path, sizeof(path));
	file = model_open(path, access_wanted == GENERIC_WRITE ? O_WRONLY | O_CREAT | O_TRUNC : O_RDONLY);
	if (!model_done(file < 0 ? -1 : 0))
		return INVALID_HANDLE_VALUE;
	handle = platform_handle_new(_platform_handle_file, NULL, NULL);
	handle->file = file;
	return handle;
}
static BOOL ReadFile(HANDLE handle, void *data, DWORD size, DWORD *size_read, void *overlapped)
{
	ssize_t count = read(((struct platform_handle *)handle)->file, data, size);

	(void)overlapped;
	*size_read = count < 0 ? 0 : (DWORD)count;
	return count >= 0;
}
static BOOL WriteFile(HANDLE handle, const void *data, DWORD size, DWORD *size_written, void *overlapped)
{
	ssize_t count = model_write(((struct platform_handle *)handle)->file, data, size);

	(void)overlapped;
	*size_written = count < 0 ? 0 : (DWORD)count;
	return count >= 0;
}
static BOOL FlushFileBuffers(HANDLE handle) { return model_done(model_fsync(((struct platform_handle *)handle)->file)); }
static BOOL CloseHandle(HANDLE closed)
{
	struct platform_handle *handle = closed;
	int result = 0;

	if (handle->file >= 0)
		result = model_close(handle->file);
	if (handle->folder)
		closedir(handle->folder);
	if (handle->destroy)
		handle->destroy(handle);
	free(handle);
	return model_done(result);
}
static BOOL FindNextFileA(HANDLE found, WIN32_FIND_DATAA *data)
{
	struct platform_handle *handle = found;
	struct dirent *entry;
	struct stat status;
	char path[1400];

	do
		entry = readdir(handle->folder);
	while (entry && (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")));
	if (!entry)
		return FALSE;
	snprintf(path, sizeof(path), "%s/%s", handle->path, entry->d_name);
	snprintf(data->cFileName, sizeof(data->cFileName), "%s", entry->d_name);
	data->dwFileAttributes = stat(path, &status) == 0 && S_ISDIR(status.st_mode) ? FILE_ATTRIBUTE_DIRECTORY : 0;
	return TRUE;
}
static HANDLE FindFirstFileA(const char *pattern, WIN32_FIND_DATAA *data)
{
	struct platform_handle *handle = platform_handle_new(_platform_handle_find, NULL, NULL);
	char directory[600];

	snprintf(directory, sizeof(directory), "%.*s", (int)(strlen(pattern) - 1), pattern);
	host_path_of(directory, handle->path, sizeof(handle->path));
	handle->folder = opendir(handle->path);
	if (handle->folder && FindNextFileA(handle, data))
		return handle;
	last_error = handle->folder ? ERROR_FILE_NOT_FOUND : 5;
	if (handle->folder)
		closedir(handle->folder);
	free(handle);
	return INVALID_HANDLE_VALUE;
}

/* ---- the Apple TV's backup, with its store (the app's user defaults) in a file no purge or power cut touches */

static int backup_get(void *context, unsigned char **data, size_t *size)
{
	FILE *file = fopen(context, "rb");
	struct stat status;

	if (!file)
		return 0;
	assert(fstat(fileno(file), &status) == 0 && (*data = malloc((size_t)status.st_size + 1)) != NULL);
	*size = fread(*data, 1, (size_t)status.st_size, file);
	fclose(file);
	return 1;
}
static int backup_set(void *context, const unsigned char *data, size_t size)
{
	FILE *file;

	/* (the system's own store takes the archive or the app ends before it: it does not fail by halves) */
	if (!strcmp(fault_kind, "kill"))
		(void)step(0);
	file = fopen(context, "wb");
	assert(file && fwrite(data, 1, size, file) == size);
	return fclose(file);
}
static int backup_enabled;
static char backup_path[600];
static const defaults_backup_store backup_store = { backup_path, backup_get, backup_set, NULL };

static void backup_pass(void)
{
	defaults_backup_summary summary = { 0 };

	if (backup_enabled)
		defaults_backup_save(case_folder, &backup_store, DEFAULTS_BACKUP_LIMIT, &summary);
}

/* fake: the host asks for the pass on its own queue; here it runs at once */
void host_save_folder_removed(void) { backup_pass(); }
void host_save_folder_removing(const char *folder_path)
{
	if (backup_enabled)
		defaults_backup_removing(case_folder, folder_path);
}
#ifdef SAVE_ATOMIC_HOST_WRITER
/* a write the worker is held in, until a delete asks for its folder or the run lets it go (queued_checkpoint) */
static atomic_int worker_held;
static int held_io_open(void *context, const char *path, int create)
{
	assert(TEST_WAIT_UNTIL(!atomic_load(&worker_held)));
	return model_io_open(context, path, create);
}

/* fake: the host's import is the real writer */
void host_save_withdraw_folder(const char *folder_path)
{
	atomic_store(&worker_held, 0);
	save_writer_withdraw_folder(folder_path);
}
#endif

/* ---- the game's saved game */

static boolean saved_game_persist_allowed(void) { return TRUE; }
static void save_directory_for(const char *root_path, const wchar_t *name, char *directory, unsigned long size);

static boolean game_state_get_persistent_storage_path(char *path)
{
	save_directory_for("u:\\", L"old", path, 256);
	return TRUE;
}

/* fake: the blank saved game a new profile's folder gets, short */
static void game_state_create_persistent_storage(const char *directory)
{
	static const byte zeroes[64];
	char path[300];
	DWORD written;
	HANDLE file;

	snprintf(path, sizeof(path), "%ssavegame.bin", directory);
	file = CreateFileA(path, GENERIC_WRITE, 0, NULL, CREATE_NEW, 0, NULL);
	if (file == INVALID_HANDLE_VALUE)
		return;
	WriteFile(file, zeroes, sizeof(zeroes), &written, NULL);
	CloseHandle(file);
}
