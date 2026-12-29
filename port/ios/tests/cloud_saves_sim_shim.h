/* Force-included (-include) ahead of port/runtime/cloud_saves.c when it is built for the simulator
   (cloud_saves_sim.c). The engine's source is not changed: its calls that change a file, hold a
   handle, a lock or memory go through the simulator, which counts them (an app can be ended before
   any of them), gives the files the simulated device's clock, and takes back what an ended app held. */
#ifndef SIM_SHIM_H
#define SIM_SHIM_H

#include <dirent.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

int sim_unlink(const char *path);
int sim_rmdir(const char *path);
int sim_rename(const char *from, const char *to);
int sim_mkdir(const char *path, mode_t mode);
FILE *sim_fopen(const char *path, const char *mode);
int sim_fclose(FILE *file);
int sim_open(const char *path, int flags, ...);
int sim_close(int fd);
DIR *sim_opendir(const char *path);
int sim_closedir(DIR *dir);
int sim_fsync(int fd);
ssize_t sim_write(int fd, const void *data, size_t size);
void *sim_malloc(size_t size);
void *sim_calloc(size_t count, size_t size);
void *sim_realloc(void *pointer, size_t size);
void sim_free(void *pointer);
char *sim_strdup(const char *text);
int sim_mutex_lock(pthread_mutex_t *mutex);
int sim_mutex_unlock(pthread_mutex_t *mutex);

#define unlink(...) sim_unlink(__VA_ARGS__)
#define rmdir(...) sim_rmdir(__VA_ARGS__)
#define rename(...) sim_rename(__VA_ARGS__)
#define mkdir(...) sim_mkdir(__VA_ARGS__)
#define fopen(...) sim_fopen(__VA_ARGS__)
#define fclose(...) sim_fclose(__VA_ARGS__)
#define open(...) sim_open(__VA_ARGS__)
#define close(...) sim_close(__VA_ARGS__)
#define opendir(...) sim_opendir(__VA_ARGS__)
#define closedir(...) sim_closedir(__VA_ARGS__)
#define fsync(...) sim_fsync(__VA_ARGS__)
#define write(...) sim_write(__VA_ARGS__)
#define malloc(...) sim_malloc(__VA_ARGS__)
#define calloc(...) sim_calloc(__VA_ARGS__)
#define realloc(...) sim_realloc(__VA_ARGS__)
#define free(...) sim_free(__VA_ARGS__)
#define strdup(...) sim_strdup(__VA_ARGS__)
#define pthread_mutex_lock(...) sim_mutex_lock(__VA_ARGS__)
#define pthread_mutex_unlock(...) sim_mutex_unlock(__VA_ARGS__)

#endif
