/* The few SDL file calls port/linux/src/xiso.c makes, over the C library, so tools/ios_xiso_test.py can run that reader
without SDL. */
#pragma once
#include <dirent.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

typedef int64_t Sint64;
typedef FILE SDL_IOStream;
typedef struct { Sint64 size; } SDL_PathInfo;
typedef enum { SDL_ENUM_CONTINUE } SDL_EnumerationResult;
typedef SDL_EnumerationResult (*SDL_EnumerateDirectoryCallback)(void *context, const char *directory, const char *name);
#define SDL_IO_SEEK_SET SEEK_SET

static inline const char *SDL_GetError(void) { return strerror(errno); }
static inline SDL_IOStream *SDL_IOFromFile(const char *path, const char *mode) { return fopen(path, mode); }
static inline Sint64 SDL_SeekIO(SDL_IOStream *file, Sint64 offset, int whence) { return fseeko(file, offset, whence) ? -1 : ftello(file); }
static inline size_t SDL_ReadIO(SDL_IOStream *file, void *bytes, size_t size) { return fread(bytes, 1, size, file); }
static inline size_t SDL_WriteIO(SDL_IOStream *file, const void *bytes, size_t size) { return fwrite(bytes, 1, size, file); }
static inline bool SDL_CloseIO(SDL_IOStream *file) { return !fclose(file); }
static inline Sint64 SDL_GetIOSize(SDL_IOStream *file) { struct stat info; return fstat(fileno(file), &info) ? -1 : info.st_size; }
static inline bool SDL_GetPathInfo(const char *path, SDL_PathInfo *out) { struct stat info; if (stat(path, &info)) return false; out->size = info.st_size; return true; }
static inline bool SDL_RemovePath(const char *path) { return !remove(path); }
static inline bool SDL_CreateDirectory(const char *path) { return !mkdir(path, 0755); }
static inline bool SDL_RenamePath(const char *from, const char *to) { return !rename(from, to); }
static inline bool SDL_EnumerateDirectory(const char *path, SDL_EnumerateDirectoryCallback callback, void *context) {
	char folder[4096];
	struct dirent *item;
	DIR *directory = opendir(path);

	if (!directory) return false;
	snprintf(folder, sizeof(folder), "%s/", path);
	while ((item = readdir(directory)))
		if (strcmp(item->d_name, ".") && strcmp(item->d_name, "..")) callback(context, folder, item->d_name);
	closedir(directory);
	return true;
}
