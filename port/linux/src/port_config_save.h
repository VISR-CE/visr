/* Saving config.toml, for the game (port_config.c) and the host (port/ios/host/host_config.c): the file is replaced
whole or left as it was, and a lock file keeps one's read-modify-write from landing over the other's. Header-only, so
each side builds it without a source list. (The main line has these in port_config_text.h, beside its TOML scanner.) */
#pragma once
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* four builds read and write config.toml with this header: the host and desktop-on-Apple builds (POSIX), the iOS
guest (the game's own ILP32 libc, which has stdio and rename but no stat, flock, mkstemp or fsync), the Linux game
(compiled against ISO C with port/linux/include's sys/stat.h standing in for glibc's: it declares no stat, umask or
fchmod, and the POSIX names are hidden), and Windows. Only the first takes the POSIX calls. */
#if defined(HALO_ILP32)
#define CONFIG_TEXT_GUEST 1
#elif !defined(_WIN32)
#include <sys/stat.h>
#ifdef __HALO_LINUX_SYS_STAT_H   /* (the game's own sys/stat.h: port/linux/include/sys/stat.h) */
#define CONFIG_TEXT_GAME_LIBC 1
#else
#define CONFIG_TEXT_POSIX 1
#endif
#endif
#ifdef CONFIG_TEXT_POSIX
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>
#elif defined(_WIN32)
/* (Windows is not a VISR target: this branch, and the Windows half of config_save_atomic, have not been compiled or
run. They are here so the source stays buildable in principle.) */
#include <windows.h>
#endif

#ifdef CONFIG_TEXT_GUEST
int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size);
/* the host's file lock (host_config.c, which takes it with config_file_lock below): the guest's libc has no flock */
int host_config_file_lock(const char *path);
void host_config_file_unlock(int descriptor);
#endif

/* an exclusive lock on the file for a read-modify-write, held by whoever calls this until config_file_unlock: the
game and the host both change config.toml, and without it one's change can land over the other's. A lock file beside
the file, so it holds across threads and processes; -1 when there is none to take (it does not stop the write) */
static inline int config_file_lock(const char *path)
{
#ifdef CONFIG_TEXT_POSIX
	char lock_path[PATH_MAX + 8];
	int descriptor;

	if (snprintf(lock_path, sizeof(lock_path), "%s.lock", path) >= (int)sizeof(lock_path))
		return -1;
	descriptor = open(lock_path, O_RDWR | O_CREAT | O_CLOEXEC, 0644);
	if (descriptor >= 0 && flock(descriptor, LOCK_EX) != 0)
	{
		close(descriptor);
		return -1;
	}
	return descriptor;
#elif defined(HALO_ILP32)   /* (CONFIG_TEXT_GUEST) */
	return host_config_file_lock(path);
#else
	(void)path;
	return -1;
#endif
}

static inline void config_file_unlock(int descriptor)
{
#ifdef CONFIG_TEXT_POSIX
	if (descriptor >= 0)
	{
		flock(descriptor, LOCK_UN);
		close(descriptor);
	}
#elif defined(HALO_ILP32)   /* (CONFIG_TEXT_GUEST) */
	host_config_file_unlock(descriptor);
#else
	(void)descriptor;
#endif
}

/* text saved at path whole or not at all: written to a temporary file of its own in the same folder, made durable,
and renamed over the file, so a reader (the host reads config.toml while the game writes it) sees the old file or the
new one, never half of one. A link is written through to its target, and the file keeps its mode. 1 on success */
static inline int config_save_atomic(const char *path, const char *text)
{
	size_t length = strlen(text);
#ifdef CONFIG_TEXT_POSIX
	char target[PATH_MAX], temporary[PATH_MAX + 16], folder[PATH_MAX];
	struct stat info;
	mode_t mode;
	int descriptor, written = 0, directory;
	const char *slash;
	size_t offset = 0;

	if (!realpath(path, target) && snprintf(target, sizeof(target), "%s", path) >= (int)sizeof(target))
		return 0;
	if (snprintf(temporary, sizeof(temporary), "%s.XXXXXX", target) >= (int)sizeof(temporary))
		return 0;
	if (!stat(target, &info))
		mode = info.st_mode & 07777;
	else
	{
		mode_t mask = umask(0);

		umask(mask);
		mode = 0666 & ~mask;
	}
	descriptor = mkstemp(temporary);
	if (descriptor < 0)
		return 0;
	while (offset < length)
	{
		ssize_t count = write(descriptor, text + offset, length - offset);

		if (count < 0 && errno == EINTR)
			continue;
		if (count <= 0)
			break;
		offset += (size_t)count;
	}
	written = offset == length && fchmod(descriptor, mode) == 0 && fsync(descriptor) == 0;
	written = close(descriptor) == 0 && written;
	if (!written || rename(temporary, target))
	{
		unlink(temporary);
		return 0;
	}
	/* (the rename made durable too: the folder's entry) */
	slash = strrchr(target, '/');
	snprintf(folder, sizeof(folder), "%.*s", slash ? (int)(slash - target) : 1, slash ? target : ".");
	directory = open(slash == target ? "/" : folder, O_RDONLY);
	if (directory >= 0)
	{
		fsync(directory);
		close(directory);
	}
	return 1;
#elif defined(HALO_ILP32)   /* (CONFIG_TEXT_GUEST) */
	/* the game's own libc has no stat, mkstemp or fsync: the file goes through the host's replacement of a save-root file
	(port/runtime/save_writer.c, the one the game's profile and game-type saves use): a temporary file in the target's
	folder, synced, renamed over it, and the folder synced. The caller's file lock (config_file_lock, the host's) is held around it. */
	return host_save_replace_file(path, path, text, (unsigned int)length);
#elif defined(CONFIG_TEXT_GAME_LIBC)
	/* the Linux game: a temporary file beside the file, renamed over it. No lock, no flush of the data, no mode kept
	and no link followed (the game's libc declares none of what those need) */
	char temporary[1024];
	FILE *file;
	int written;

	if (snprintf(temporary, sizeof(temporary), "%s.tmp", path) >= (int)sizeof(temporary))
		return 0;
	file = fopen(temporary, "wb");
	if (!file)
		return 0;
	written = fwrite(text, 1, length, file) == length && fflush(file) == 0;
	written = fclose(file) == 0 && written;
	if (!written || rename(temporary, path))
	{
		remove(temporary);
		return 0;
	}
	return 1;
#else
	/* (untested: no lock, no flush of the data, and ANSI paths: a non-ASCII install path is not handled) */
	char temporary[MAX_PATH + 16];
	FILE *file;
	int written;

	if (snprintf(temporary, sizeof(temporary), "%s.%lu.tmp", path, (unsigned long)GetCurrentProcessId()) >=
		(int)sizeof(temporary))
		return 0;
	file = fopen(temporary, "wb");
	if (!file)
		return 0;
	written = fwrite(text, 1, length, file) == length && fflush(file) == 0;
	written = fclose(file) == 0 && written;
	/* (a rename that replaces: C's rename fails when the file is there) */
	if (!written || !MoveFileExA(temporary, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
	{
		remove(temporary);
		return 0;
	}
	return 1;
#endif
}
