/* Force-included ahead of port/runtime/defaults_backup.c for the model run (save_model.h): its calls that change the
   disk go through the model's, which can fail each one or end the app there. */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>
int model_open(const char *path, int flags, ...);
ssize_t model_write(int file, const void *data, size_t size);
int model_fsync(int file);
int model_close(int file);
int model_link(const char *from, const char *to);
int model_unlink(const char *path);
int model_mkdir(const char *path, mode_t mode);
#define open(...) model_open(__VA_ARGS__)
#define write(...) model_write(__VA_ARGS__)
#define fsync(...) model_fsync(__VA_ARGS__)
#define close(...) model_close(__VA_ARGS__)
#define link(...) model_link(__VA_ARGS__)
#define unlink(...) model_unlink(__VA_ARGS__)
#define mkdir(...) model_mkdir(__VA_ARGS__)
