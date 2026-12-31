/* defaults_backup.h: the archive of the player's small files and putting them back. */
#include "defaults_backup.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define ARCHIVE_MAGIC "VISRBAK1"
#define ARCHIVE_MAGIC_SIZE 8
#define ENTRY_FIXED_SIZE (2 + 8 + 4 + 4)
#define RESTORING_SUFFIX ".restoring"
#define MARK_FILE "save/.defaults-backup"
#define REMOVED_FOLDER "save/.defaults-backup-removed"
#define PATH_SIZE 1024
#define UNIT_FILES 2
#define UDATA "save/u/UDATA"
#define PROFILE_FILE "blam.sav"
#define VARIANT_FILE "blam.lst"
#define META_FILE "SaveMeta.xbx"
#if defined(__APPLE__)
#define MODIFIED(st) ((st).st_mtimespec)
#define CHANGED(st) ((st).st_ctimespec)
#else
#define MODIFIED(st) ((st).st_mtim)
#define CHANGED(st) ((st).st_ctim)
#endif

/* settings first, then profiles, then game types */
enum unit_kind { UNIT_SETTINGS, UNIT_PROFILE, UNIT_GAME_TYPE, UNIT_KINDS };
static const char *const SETTINGS_FILES[] = {"config.toml", "save/z/lastprof.txt", "save/z/lastmpvr.txt"};
static const char *const KIND_NAMES[UNIT_KINDS] = {"setting", "profile", "game type"};

typedef struct unit {
	enum unit_kind kind;
	long long modified;
	char paths[UNIT_FILES][PATH_SIZE]; /* relative to the data folder */
	int count;
} unit;

typedef struct buffer {
	unsigned char *data;
	size_t size, capacity;
	int failed;
} buffer;

static void logf_store(const defaults_backup_store *store, const char *format, ...) {
	char message[512];
	va_list arguments;
	if (!store->log)
		return;
	va_start(arguments, format);
	vsnprintf(message, sizeof(message), format, arguments);
	va_end(arguments);
	store->log(store->context, message);
}

static void put(buffer *out, const void *data, size_t size) {
	if (out->failed)
		return;
	if (out->size + size > out->capacity) {
		size_t capacity = out->capacity ? out->capacity : 4096;
		while (capacity < out->size + size)
			capacity *= 2;
		unsigned char *grown = realloc(out->data, capacity);
		if (!grown) {
			out->failed = 1;
			return;
		}
		out->data = grown;
		out->capacity = capacity;
	}
	memcpy(out->data + out->size, data, size);
	out->size += size;
}

static void put_number(buffer *out, uint64_t value, int bytes) {
	unsigned char little[8];
	for (int i = 0; i < bytes; i++)
		little[i] = (unsigned char)(value >> (8 * i));
	put(out, little, (size_t)bytes);
}

static uint64_t get_number(const unsigned char *data, int bytes) {
	uint64_t value = 0;
	for (int i = 0; i < bytes; i++)
		value |= (uint64_t)data[i] << (8 * i);
	return value;
}

static int full_path(char *out, size_t size, const char *root, const char *relative) {
	int written = snprintf(out, size, "%s/%s", root, relative);
	return written > 0 && (size_t)written < size;
}

static int unit_add(unit *u, const char *root, const char *relative, int required) {
	char path[PATH_SIZE];
	struct stat st;
	if (!full_path(path, sizeof(path), root, relative) || stat(path, &st) != 0 || !S_ISREG(st.st_mode))
		return required ? -1 : 0;
	if (u->count >= UNIT_FILES || strlen(relative) >= PATH_SIZE)
		return -1;
	snprintf(u->paths[u->count++], PATH_SIZE, "%s", relative);
	if ((long long)st.st_mtime > u->modified)
		u->modified = (long long)st.st_mtime;
	return 1;
}

static int unit_order(const void *a, const void *b) {
	const unit *x = a, *y = b;
	if (x->kind != y->kind)
		return x->kind < y->kind ? -1 : 1;
	if (x->kind == UNIT_SETTINGS)
		return 0; /* qsort is not stable, so settings keep their order through the index below */
	if (x->modified != y->modified)
		return x->modified > y->modified ? -1 : 1;
	return strcmp(x->paths[0], y->paths[0]);
}

/* every unit present under the data folder, in priority order */
static unit *collect_units(const char *root, int *count) {
	int capacity = 16, n = 0;
	unit *units = calloc((size_t)capacity, sizeof(*units));
	char folder[PATH_SIZE];
	if (!units)
		return NULL;
	for (size_t i = 0; i < sizeof(SETTINGS_FILES) / sizeof(*SETTINGS_FILES); i++) {
		unit *u = &units[n];
		memset(u, 0, sizeof(*u));
		u->kind = UNIT_SETTINGS;
		if (unit_add(u, root, SETTINGS_FILES[i], 1) > 0) {
			u->modified = -(long long)i; /* keeps config.toml first among the settings */
			n++;
		}
	}
	DIR *directory = full_path(folder, sizeof(folder), root, UDATA) ? opendir(folder) : NULL;
	struct dirent *entry;
	while (directory && (entry = readdir(directory))) {
		char relative[PATH_SIZE];
		if (entry->d_name[0] == '.')
			continue;
		if (n == capacity) {
			unit *grown = realloc(units, (size_t)capacity * 2 * sizeof(*units));
			if (!grown)
				break;
			units = grown;
			capacity *= 2;
		}
		unit *u = &units[n];
		memset(u, 0, sizeof(*u));
		u->kind = UNIT_PROFILE;
		snprintf(relative, sizeof(relative), "%s/%s/%s", UDATA, entry->d_name, PROFILE_FILE);
		if (unit_add(u, root, relative, 1) <= 0) {
			u->kind = UNIT_GAME_TYPE;
			snprintf(relative, sizeof(relative), "%s/%s/%s", UDATA, entry->d_name, VARIANT_FILE);
			if (unit_add(u, root, relative, 1) <= 0)
				continue; /* a campaign saved game's folder, or something else */
		}
		snprintf(relative, sizeof(relative), "%s/%s/%s", UDATA, entry->d_name, META_FILE);
		unit_add(u, root, relative, 0);
		n++;
	}
	if (directory)
		closedir(directory);
	/* the settings, kept apart from the sort so their order is fixed */
	int settings = 0;
	while (settings < n && units[settings].kind == UNIT_SETTINGS)
		settings++;
	qsort(units + settings, (size_t)(n - settings), sizeof(*units), unit_order);
	*count = n;
	return units;
}

static unsigned char *read_file(const char *path, size_t limit, size_t *size, struct stat *st) {
	FILE *file = fopen(path, "rb");
	unsigned char *data = NULL;
	if (!file)
		return NULL;
	if (fstat(fileno(file), st) == 0 && S_ISREG(st->st_mode) && (size_t)st->st_size <= limit) {
		data = malloc(st->st_size ? (size_t)st->st_size : 1);
		if (data && fread(data, 1, (size_t)st->st_size, file) != (size_t)st->st_size) {
			free(data);
			data = NULL;
		}
		*size = (size_t)st->st_size;
	}
	fclose(file);
	return data;
}

/* appends the unit's entries if they fit in `limit`; 1 when added, 0 when left out */
static int append_unit(buffer *out, const unit *u, const char *root, size_t limit) {
	unsigned char *data[UNIT_FILES] = {0};
	size_t sizes[UNIT_FILES] = {0};
	struct stat stats[UNIT_FILES];
	size_t needed = 0;
	int ok = 1;
	for (int i = 0; i < u->count && ok; i++) {
		char path[PATH_SIZE];
		ok = full_path(path, sizeof(path), root, u->paths[i]) &&
		     (data[i] = read_file(path, limit, &sizes[i], &stats[i])) != NULL;
		needed += ENTRY_FIXED_SIZE + strlen(u->paths[i]) + sizes[i];
	}
	ok = ok && out->size + needed <= limit;
	for (int i = 0; i < u->count && ok; i++) {
		put_number(out, strlen(u->paths[i]), 2);
		put(out, u->paths[i], strlen(u->paths[i]));
		put_number(out, (uint64_t)(int64_t)MODIFIED(stats[i]).tv_sec, 8);
		put_number(out, (uint64_t)MODIFIED(stats[i]).tv_nsec, 4);
		put_number(out, sizes[i], 4);
		put(out, data[i], sizes[i]);
	}
	for (int i = 0; i < UNIT_FILES; i++)
		free(data[i]);
	return ok;
}

/* how many of an archive's files have a path that starts with `start`; 0 for a damaged archive, or anything else */
static int archive_names(const unsigned char *data, size_t size, const char *start, size_t start_length) {
	size_t at = ARCHIVE_MAGIC_SIZE + 4;
	int found = 0;
	if (size < at || memcmp(data, ARCHIVE_MAGIC, ARCHIVE_MAGIC_SIZE))
		return 0;
	uint32_t count = (uint32_t)get_number(data + ARCHIVE_MAGIC_SIZE, 4);
	for (uint32_t i = 0; i < count; i++) {
		if (size - at < 2)
			return 0;
		size_t length = (size_t)get_number(data + at, 2);
		if (size - at < ENTRY_FIXED_SIZE + length)
			return 0;
		found += length >= start_length && !memcmp(data + at + 2, start, start_length);
		at += ENTRY_FIXED_SIZE + length;
		if (size - at < (size_t)get_number(data + at - 4, 4))
			return 0;
		at += (size_t)get_number(data + at - 4, 4);
	}
	return found;
}

/* The number of files in a stored archive and whether config.toml is one of them; 0 files for anything else. A tvOS
   purge of Caches removes config.toml and every unit with it, while a player deleting a profile leaves config.toml.
   A config.toml that is in the folder and not in the archive (over the budget, or unreadable) is no purge: the
   archive goes on without it, so the profiles stay up to date. */
static int archive_inventory(const unsigned char *data, size_t size, int *has_settings) {
	*has_settings = archive_names(data, size, SETTINGS_FILES[0], strlen(SETTINGS_FILES[0])) > 0;
	return archive_names(data, size, "", 0);
}

size_t defaults_backup_room(size_t others, size_t stored) {
	size_t room = others < DEFAULTS_BACKUP_SYSTEM_LIMIT ? DEFAULTS_BACKUP_SYSTEM_LIMIT - others : 0;
	return room < stored && others + stored <= DEFAULTS_BACKUP_SYSTEM_STORED ? stored : room;
}

static int make_parents(char *path);

/* Whether the folder still is the one the archive goes with: the mark is written once the archive's files are in the
   folder and nothing else writes it, so a folder without it was emptied, whatever the running app put in it since. */
static int marked(const char *data_root) {
	char path[PATH_SIZE];
	struct stat st;
	return full_path(path, sizeof(path), data_root, MARK_FILE) && stat(path, &st) == 0;
}

static int mark(const char *data_root) {
	char path[PATH_SIZE];
	if (!full_path(path, sizeof(path), data_root, MARK_FILE) || make_parents(path) != 0)
		return 0;
	int file = open(path, O_WRONLY | O_CREAT, 0644);
	return file >= 0 && close(file) == 0;
}

/* ---- the folders being removed: an empty file in REMOVED_FOLDER for each, there from before its first file goes until
   no stored archive holds it, so that an app that ends in between does not find the folder put back. A purge takes the
   notes with everything else, and then every file comes back. */

static int removed_note(char *out, size_t size, const char *root, const char *slot) {
	int written = snprintf(out, size, "%s/" REMOVED_FOLDER "/%s", root, slot);
	return written > 0 && (size_t)written < size;
}

static int sync_folder(const char *path) {
	int folder = open(path, O_RDONLY);
	if (folder < 0)
		return -1;
	int status = fsync(folder);
	close(folder);
	return status;
}

int defaults_backup_removing(const char *data_root, const char *folder) {
	static const char parent[] = "/" UDATA "/";
	char path[PATH_SIZE], slot[PATH_SIZE];
	const char *at = NULL;
	for (const char *next = strstr(folder, parent); next; next = strstr(next + 1, parent))
		at = next + sizeof(parent) - 1;
	if (!at)
		return 0; /* not a folder the archive holds */
	snprintf(slot, sizeof(slot), "%s", at);
	slot[strcspn(slot, "/")] = 0;
	if (!slot[0] || slot[0] == '.')
		return 0;
	if (!removed_note(path, sizeof(path), data_root, slot) || make_parents(path) != 0)
		return -1;
	int file = open(path, O_WRONLY | O_CREAT, 0644);
	if (file < 0)
		return -1;
	/* (a note an earlier removal left is as old as this one from here on: see made_anew) */
	int status = futimens(file, NULL) == 0 && fsync(file) == 0 ? 0 : -1;
	close(file);
	/* the note's name, and the notes folder's */
	for (int i = 0; i < 2; i++) {
		*strrchr(path, '/') = 0;
		if (sync_folder(path) != 0)
			status = -1;
	}
	return status;
}

/* whether the archive's file at `relative` is in a folder with a note */
static int being_removed(const char *data_root, const char *relative) {
	char path[PATH_SIZE], slot[PATH_SIZE];
	struct stat st;
	if (strncmp(relative, UDATA "/", sizeof(UDATA)) != 0)
		return 0;
	snprintf(slot, sizeof(slot), "%s", relative + sizeof(UDATA));
	slot[strcspn(slot, "/")] = 0;
	return removed_note(path, sizeof(path), data_root, slot) && lstat(path, &st) == 0;
}

/* a folder the game lists: the name file beside a profile or a game type */
static int slot_complete(const char *data_root, const char *slot) {
	static const char *const files[] = {META_FILE, PROFILE_FILE, VARIANT_FILE};
	int there[3];
	for (int i = 0; i < 3; i++) {
		char path[PATH_SIZE];
		struct stat st;
		int written = snprintf(path, sizeof(path), "%s/" UDATA "/%s/%s", data_root, slot, files[i]);
		there[i] = written > 0 && (size_t)written < sizeof(path) && stat(path, &st) == 0;
	}
	return there[0] && (there[1] || there[2]);
}

static int earlier(struct timespec a, struct timespec b) {
	return a.tv_sec != b.tv_sec ? a.tv_sec < b.tv_sec : a.tv_nsec < b.tv_nsec;
}

/* whether the noted folder is one the player made after the removal, all of it there before `began`. The change time is
   the one no save, restore or cloud download sets back; a clock that was moved keeps the note. */
static int made_anew(const char *data_root, const char *slot, const char *note, struct timespec began) {
	char path[PATH_SIZE];
	struct stat noted, meta;
	int written = snprintf(path, sizeof(path), "%s/" UDATA "/%s/" META_FILE, data_root, slot);
	return written > 0 && (size_t)written < sizeof(path) && slot_complete(data_root, slot) && stat(note, &noted) == 0 &&
	       stat(path, &meta) == 0 && earlier(MODIFIED(noted), CHANGED(meta)) && earlier(CHANGED(meta), began);
}

/* Drops the notes that are done with. After a pass that began at `began` (`archive`, what is stored now): those of
   folders the archive does not hold, and of folders the player made anew, whose new files it holds. At a launch (no `archive`), when nothing is being removed: those of folders that are whole, because the app
   ended before the first file went or the player made the folder anew. */
static void drop_notes(const char *data_root, const unsigned char *archive, size_t size, struct timespec began) {
	char path[PATH_SIZE];
	DIR *directory = full_path(path, sizeof(path), data_root, REMOVED_FOLDER) ? opendir(path) : NULL;
	struct dirent *entry;
	while (directory && (entry = readdir(directory))) {
		char prefix[PATH_SIZE];
		if (entry->d_name[0] == '.')
			continue;
		int length = snprintf(prefix, sizeof(prefix), UDATA "/%s/", entry->d_name);
		if (!removed_note(path, sizeof(path), data_root, entry->d_name))
			continue;
		if (archive ? archive_names(archive, size, prefix, (size_t)length) == 0 ||
		                  made_anew(data_root, entry->d_name, path, began)
		            : slot_complete(data_root, entry->d_name))
			unlink(path);
	}
	if (directory)
		closedir(directory);
}

static int restore_missing(const char *data_root, const defaults_backup_store *store, defaults_backup_summary *summary);

int defaults_backup_save(const char *data_root, const defaults_backup_store *store, size_t limit,
                         defaults_backup_summary *summary) {
	defaults_backup_summary result = {0};
	buffer out = {0};
	int count = 0, status = 0;
	/* The system emptied the folder while the app was suspended, or this build never marked it: the archive may be the
	   only copy, so its files go back before a new one is made of what is there. */
	if (!marked(data_root)) {
		defaults_backup_summary restored = {0};
		if (restore_missing(data_root, store, &restored) != 0 && restored.failed) {
			result.kept_previous = 1;
			logf_store(store, "backup: %d files could not be put back, keeping the stored archive", restored.failed);
			if (summary)
				*summary = result;
			return 0;
		}
	}
	int was_marked = mark(data_root);
	struct timespec began;
	clock_gettime(CLOCK_REALTIME, &began);
	unit *units = collect_units(data_root, &count);
	size_t count_at;
	if (!units)
		return -1;
	unsigned char *stored = NULL;
	size_t stored_size = 0;
	int has = store->get(store->context, &stored, &stored_size);
	size_t room = store->room ? store->room(store->context, has ? stored_size : 0) : limit;
	if (room < limit)
		limit = room;
	put(&out, ARCHIVE_MAGIC, ARCHIVE_MAGIC_SIZE);
	count_at = out.size;
	put_number(&out, 0, 4);
	for (int i = 0; i < count; i++) {
		if (append_unit(&out, &units[i], data_root, limit)) {
			result.files += units[i].count;
			continue;
		}
		result.units_left_out++;
		logf_store(store, "backup: %s %s left out, over the %zu-byte budget or unreadable", KIND_NAMES[units[i].kind],
		           units[i].paths[0], limit);
	}
	free(units);
	if (out.failed) {
		free(stored);
		free(out.data);
		return -1;
	}
	for (int i = 0; i < 4; i++)
		out.data[count_at + i] = (unsigned char)((uint32_t)result.files >> (8 * i));
	result.bytes = out.size;
	int stored_has_settings = 0, new_has_settings = 0;
	int stored_files = has ? archive_inventory(stored, stored_size, &stored_has_settings) : 0;
	archive_inventory(out.data, out.size, &new_has_settings);
	/* (asked after the files were read, so a purge that ran meanwhile counts as one) */
	struct stat settings;
	char settings_path[PATH_SIZE];
	int purged = (was_marked && !marked(data_root)) ||
	             (!new_has_settings && !(full_path(settings_path, sizeof(settings_path), data_root, SETTINGS_FILES[0]) &&
	                                     stat(settings_path, &settings) == 0));
	if (has && stored_files > 0 && purged) {
		/* config.toml or the mark is gone: the system purged the folder, not the player. Keep the archive that can bring
		   the files back. */
		result.kept_previous = 1;
		logf_store(store, "backup: the data folder was emptied (%d files now, %d stored), keeping the stored archive",
		           result.files, stored_files);
	} else if (room < stored_size && result.units_left_out) {
		/* what is stored holds more of the player's files than would fit beside the app's other defaults */
		status = -1;
		logf_store(store, "backup: %zu bytes of room, the stored %zu bytes stay", room, stored_size);
	} else if (!has || stored_size != out.size || memcmp(stored, out.data, out.size)) {
		status = store->set(store->context, out.data, out.size) == 0 ? 0 : -1;
		result.stored = status == 0;
		if (status)
			logf_store(store, "backup: the store refused %zu bytes", out.size);
	}
	if (status == 0 && !result.kept_previous)
		drop_notes(data_root, out.data, out.size, began);
	free(stored);
	free(out.data);
	if (summary)
		*summary = result;
	return status;
}

/* a relative path inside the data folder: no leading slash, no empty, "." or ".." part */
static int safe_path(const char *path) {
	const char *part = path;
	if (!*path || *path == '/')
		return 0;
	while (*part) {
		const char *end = strchr(part, '/');
		size_t length = end ? (size_t)(end - part) : strlen(part);
		if (length == 0 || (length == 1 && part[0] == '.') || (length == 2 && part[0] == '.' && part[1] == '.'))
			return 0;
		if (!end)
			break;
		part = end + 1;
	}
	return 1;
}

static int make_parents(char *path) {
	for (char *slash = strchr(path + 1, '/'); slash; slash = strchr(slash + 1, '/')) {
		*slash = 0;
		int made = mkdir(path, 0755) == 0 || errno == EEXIST;
		*slash = '/';
		if (!made)
			return -1;
	}
	return 0;
}

/* writes a missing file beside itself and links it into place, which fails rather than replace a file */
static int restore_file(const char *path, const unsigned char *data, size_t size, long long seconds, long nanoseconds) {
	char temporary[PATH_SIZE + 16], parents[PATH_SIZE];
	snprintf(parents, sizeof(parents), "%s", path);
	if (make_parents(parents) != 0)
		return -1;
	snprintf(temporary, sizeof(temporary), "%s" RESTORING_SUFFIX, path);
	int fd = open(temporary, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd < 0)
		return -1;
	size_t done = 0;
	while (done < size) {
		ssize_t wrote = write(fd, data + done, size - done);
		if (wrote <= 0) {
			close(fd);
			unlink(temporary);
			return -1;
		}
		done += (size_t)wrote;
	}
	struct timespec times[2] = {{(time_t)seconds, nanoseconds}, {(time_t)seconds, nanoseconds}};
	int ok = fsync(fd) == 0 && futimens(fd, times) == 0;
	ok = close(fd) == 0 && ok;
	ok = ok && (link(temporary, path) == 0 || errno == EEXIST);
	int saved_errno = errno;
	unlink(temporary);
	errno = saved_errno;
	return ok ? 0 : -1;
}

int defaults_backup_restore(const char *data_root, const defaults_backup_store *store,
                            defaults_backup_summary *summary) {
	drop_notes(data_root, NULL, 0, (struct timespec){0});
	return restore_missing(data_root, store, summary);
}

static int restore_missing(const char *data_root, const defaults_backup_store *store,
                           defaults_backup_summary *summary) {
	defaults_backup_summary result = {0};
	unsigned char *data = NULL;
	size_t size = 0, at;
	int status = 0;
	if (!store->get(store->context, &data, &size)) {
		if (summary)
			*summary = result;
		return 0;
	}
	if (size < ARCHIVE_MAGIC_SIZE + 4 || memcmp(data, ARCHIVE_MAGIC, ARCHIVE_MAGIC_SIZE)) {
		logf_store(store, "backup: the stored archive is not one this build reads (%zu bytes)", size);
		free(data);
		return -1;
	}
	uint32_t count = (uint32_t)get_number(data + ARCHIVE_MAGIC_SIZE, 4);
	at = ARCHIVE_MAGIC_SIZE + 4;
	for (uint32_t i = 0; i < count; i++) {
		char relative[PATH_SIZE], path[PATH_SIZE], temporary[PATH_SIZE + sizeof(RESTORING_SUFFIX)];
		struct stat st;
		if (size - at < 2)
			break;
		size_t length = (size_t)get_number(data + at, 2);
		if (length >= PATH_SIZE || size - at < ENTRY_FIXED_SIZE + length)
			break;
		memcpy(relative, data + at + 2, length);
		relative[length] = 0;
		at += 2 + length;
		long long seconds = (long long)(int64_t)get_number(data + at, 8);
		long nanoseconds = (long)get_number(data + at + 8, 4);
		size_t file_size = (size_t)get_number(data + at + 12, 4);
		at += 16;
		if (size - at < file_size || memchr(relative, 0, length) || !safe_path(relative) ||
		    !full_path(path, sizeof(path), data_root, relative)) {
			at = size + 1; /* damaged */
			break;
		}
		if (lstat(path, &st) != 0 && errno == ENOENT) {
			if (being_removed(data_root, relative)) {
				logf_store(store, "backup: %s was being removed, left out", relative);
				at += file_size;
				continue;
			}
			if (restore_file(path, data + at, file_size, seconds, nanoseconds) == 0) {
				result.files++;
				logf_store(store, "backup: put back %s (%zu bytes)", relative, file_size);
			} else {
				status = -1;
				result.failed++;
				logf_store(store, "backup: cannot put back %s: %s", relative, strerror(errno));
			}
		}
		/* (an app ended while it put this file back left its other name) */
		else if (snprintf(temporary, sizeof(temporary), "%s" RESTORING_SUFFIX, path) < (int)sizeof(temporary))
			unlink(temporary);
		at += file_size;
	}
	if (at != size) {
		logf_store(store, "backup: the stored archive is damaged");
		status = -1;
	}
	free(data);
	if (summary)
		*summary = result;
	return status;
}
