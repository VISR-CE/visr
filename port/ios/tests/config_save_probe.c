/* config.toml is replaced whole or left as it was, and the game's and the host's changes to it do not land over each
other (port/linux/src/port_config_save.h; the host's writer, port/ios/host/host_config.c). Before, the game emptied the
file and then wrote it, so an app that ended or a disk that filled in between reset every setting. */
#include <assert.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include "host_config.h"
#include "../../linux/src/port_config_save.h"

enum { ROUNDS = 200, FILLER_SIZE = 100 * 1024 };

/* the file's text; free() it */
static char *read_text(const char *path)
{
	char *text = malloc(FILLER_SIZE + 65536);
	FILE *file = fopen(path, "rb");
	size_t count;

	assert(file && text);
	count = fread(text, 1, FILLER_SIZE + 65535, file);
	fclose(file);
	text[count] = 0;
	return text;
}

static int file_is(const char *path, const char *expected)
{
	char *text = read_text(path);
	int same = !strcmp(text, expected);

	free(text);
	return same;
}

static int count_entries(void)
{
	FILE *list = popen("ls -A", "r");
	int count = 0, c;

	assert(list);
	while ((c = fgetc(list)) != EOF)
		count += c == '\n';
	pclose(list);
	return count;
}

static void check_save(void)
{
	struct stat info;
	int before;

	assert(config_save_atomic("config.toml", "[a]\nb = 1\n") && config_save_atomic("config.toml", "[a]\nb = 2\n"));
	assert(file_is("config.toml", "[a]\nb = 2\n"));
	/* the mode stays */
	assert(!chmod("config.toml", 0600) && config_save_atomic("config.toml", "[a]\nb = 3\n"));
	assert(!stat("config.toml", &info) && (info.st_mode & 0777) == 0600);
	/* a link is written through: it stays a link and its target has the text */
	assert(config_save_atomic("real.toml", "old\n") && !symlink("real.toml", "link.toml"));
	assert(config_save_atomic("link.toml", "[l]\nk = 1\n"));
	assert(!lstat("link.toml", &info) && S_ISLNK(info.st_mode) && file_is("real.toml", "[l]\nk = 1\n"));
	/* a rename that fails (the path is a folder) leaves no temporary file behind */
	assert(!mkdir("folder.toml", 0755));
	before = count_entries();
	assert(!config_save_atomic("folder.toml", "x") && count_entries() == before);
	assert(!config_save_atomic("missing/config.toml", "x"));
	/* a save that cannot be made leaves the file as it was, for the host's switch too */
	assert(!chmod(".", 0555));
	assert(!config_save_atomic("config.toml", "x") && !host_config_write_boolean("a.c", 1));
	assert(!chmod(".", 0755));
	assert(file_is("config.toml", "[a]\nb = 3\n"));
}

/* the shared file: FILLER_SIZE bytes of comments (the real file is about as long), then the tables the two writers add
to, then a last table that only a whole file has */
static void fill(void)
{
	FILE *file = fopen("shared.toml", "w");
	int written;

	assert(file);
	for (written = fprintf(file, "[filler]\n"); written < FILLER_SIZE;)
		written += fprintf(file, "# a line about as long as a setting's description\n");
	fprintf(file, "[game]\n[display]\n[end]\n");
	assert(!fclose(file) && !rename("shared.toml", "config.toml"));
}

static int shared_is_whole(void)
{
	char *text = read_text("config.toml");
	int whole = strlen(text) > FILLER_SIZE && strstr(text, "\n[end]\n") != NULL;

	free(text);
	return whole;
}

/* the game's read-modify-write (config_write): the lock, the file read, a key added to it, the file saved */
static void *write_as_the_game(void *unused)
{
	int round;

	for (round = 0; round < ROUNDS; round++)
	{
		int lock = config_file_lock("config.toml");
		char *text = read_text("config.toml"), *at = strstr(text, "[game]\n"), *changed;

		assert(at);
		at += strlen("[game]\n");
		assert(asprintf(&changed, "%.*sg%d = true\n%s", (int)(at - text), text, round, at) > 0);
		assert(config_save_atomic("config.toml", changed));
		config_file_unlock(lock);
		free(changed);
		free(text);
	}
	return unused;
}

static void *write_as_the_host(void *unused)
{
	char name[32];
	int round;

	for (round = 0; round < ROUNDS; round++)
	{
		snprintf(name, sizeof(name), "display.h%d", round);
		assert(host_config_write_boolean(name, 1));
	}
	return unused;
}

static atomic_int stop_reading;
static int torn;

static void *read_file(void *unused)
{
	while (!stop_reading)
		torn += !shared_is_whole();
	return unused;
}

static void check_two_writers(void)
{
	pthread_t game, host, reader;
	int round, missing = 0;
	char line[32], *text;

	fill();
	assert(!pthread_create(&reader, NULL, read_file, NULL) && !pthread_create(&game, NULL, write_as_the_game, NULL) &&
		!pthread_create(&host, NULL, write_as_the_host, NULL));
	pthread_join(game, NULL);
	pthread_join(host, NULL);
	stop_reading = 1;
	pthread_join(reader, NULL);
	text = read_text("config.toml");
	for (round = 0; round < ROUNDS; round++)
	{
		snprintf(line, sizeof(line), "\ng%d = true\n", round);
		missing += !strstr(text, line);
		snprintf(line, sizeof(line), "\nh%d = true\n", round);
		missing += !strstr(text, line);
	}
	free(text);
	if (torn || missing)
		fprintf(stderr, "config_save_probe: %d reads of a torn file, %d changes lost\n", torn, missing);
	assert(!torn && !missing);
}

/* the app ended at any moment of a save: the file is whole, and the next save goes through (the lock went with it) */
static void check_killed(void)
{
	int round, status;

	for (round = 0; round < 60; round++)
	{
		pid_t child;

		fill();
		child = fork();
		assert(child >= 0);
		if (!child)
		{
			write_as_the_game(NULL);
			_exit(0);
		}
		usleep((useconds_t)(500 + round * 137));
		kill(child, SIGKILL);
		assert(waitpid(child, &status, 0) == child);
		assert(shared_is_whole());
	}
	assert(host_config_write_boolean("display.after", 1));
}

int main(void)
{
	char directory[] = "/tmp/config-save-XXXXXX", command[64];

	assert(mkdtemp(directory) && !chdir(directory));   /* the host's config.toml is in the working directory */
	check_save();
	check_two_writers();
	check_killed();
	snprintf(command, sizeof(command), "rm -rf '%s'", directory);
	assert(!chdir("/") && !system(command));
	puts("config_save_probe: ok");
	return 0;
}
