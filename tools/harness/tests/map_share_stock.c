/*
MAP_SHARE_STOCK.C (test)

Map sharing's stock-map check (port/linux/game/map_share_files.c,
map_share_map_stock_check): whether a map file's content is a stock map's,
hashed on a thread of its own so the calling thread never reads the file,
pending until that thread is done, and kept for the file's path, size and
time written. The thread, the file's stamp, the hash and the verdict are
faked here. test_map_share_stock.py takes the constants (config.inc) and the
code (under_test.inc).
*/

#include "harness.h"
#include "config.inc"

#include <stdlib.h>
#include <strings.h>

#define csmemset memset
#define csmemcpy memcpy
#define csstrncpy strncpy
#define csstrcasecmp strcasecmp
#define __stdcall

enum { _map_share_file_map = 0 };
enum map_share_policy_verdict { _map_share_policy_other = 0, _map_share_policy_stock_map };
enum map_share_stock_answer { _map_share_stock_pending = 0, _map_share_stock_no, _map_share_stock_yes };

struct thread_reference { int unused; };

struct hash_job
{
	char path[MAP_SHARE_PATH_SIZE];
	unsigned long size;
	long piece_count;
	byte *piece_hashes;
	byte hash[MAP_SHARE_HASH_BYTES];
	byte content[MAP_SHARE_POLICY_CONTENT_BYTES];
	unsigned long modified;
	long campaign;
	volatile long failed;
};

struct known_hash
{
	boolean content_known;
	byte content[MAP_SHARE_POLICY_CONTENT_BYTES];
	long campaign;
};

static struct map_share_files_globals
{
	struct thread_reference *stock_thread;
	struct hash_job stock_job;
	char stock_path[MAP_SHARE_PATH_SIZE];
	unsigned long stock_size;
	unsigned long stock_modified;
	short stock_answer;
} map_share_files_globals;

/* the fake file: its stamp, whether it can be read, and whether its content is a stock map's */
static unsigned long fake_size = 1000, fake_modified = 77;
static boolean fake_exists = TRUE, fake_readable = TRUE, fake_stock = TRUE, fake_threads = TRUE;
static struct known_hash fake_known;
static boolean fake_known_found;
static char fake_known_path[MAP_SHARE_PATH_SIZE];
/* the thread: started, still running, and how many were started and remembered */
static struct thread_reference fake_thread;
static void *fake_thread_job;
static unsigned long (__stdcall *fake_thread_run)(void *);
static boolean fake_running;
static int threads_started, hashes_remembered, files_judged;

static boolean file_stamp(char const *path, unsigned long *size, unsigned long *modified)
{
	(void)path;
	if (!fake_exists)
		return FALSE;
	*size = fake_size;
	*modified = fake_modified;
	return TRUE;
}

static unsigned long __stdcall hash_job_run(void *parameter)
{
	struct hash_job *job = parameter;

	if (!fake_readable)
	{
		job->failed = TRUE;
		return 0;
	}
	job->size = fake_size;
	job->modified = fake_modified;
	memset(job->content, fake_stock ? 0x5A : 0x11, sizeof(job->content));
	job->campaign = 0;
	job->piece_hashes = malloc(4);
	return 0;
}

static boolean create_thread(int unused, unsigned long (__stdcall *run)(void *), void *job, struct thread_reference **thread)
{
	(void)unused;
	*thread = &fake_thread;
	if (!fake_threads)
		return FALSE;
	threads_started++;
	fake_thread_run = run;
	fake_thread_job = job;
	fake_running = TRUE;
	return TRUE;
}

/* the thread finishes its job */
static void thread_finish(void)
{
	fake_thread_run(fake_thread_job);
	fake_running = FALSE;
}

static boolean thread_has_exited(struct thread_reference *thread)
{
	(void)thread;
	return !fake_running;
}

static void dispose_thread(struct thread_reference *thread)
{
	(void)thread;
}

static void map_share_map_hash_remember(char const *path, byte const *hash)
{
	(void)hash;
	hashes_remembered++;
	fake_known_found = TRUE;
	strncpy(fake_known_path, path, sizeof(fake_known_path) - 1);
}

static struct known_hash *known_hash_find(char const *path, unsigned long size, unsigned long modified)
{
	(void)size;
	(void)modified;
	return fake_known_found && !strcmp(path, fake_known_path) ? &fake_known : NULL;
}

static enum map_share_policy_verdict map_share_file_judge(char const *path, short kind, unsigned long size,
	byte const *header, long header_bytes, byte const *content, long campaign)
{
	(void)path;
	(void)kind;
	(void)size;
	(void)header;
	(void)header_bytes;
	(void)campaign;
	files_judged++;
	return content[0] == 0x5A ? _map_share_policy_stock_map : _map_share_policy_other;
}

#include "under_test.inc"

#define MAP "maps/bloodgulch.map"

int main(int argc, char **argv)
{
	char const *case_name = argc > 1 ? argv[1] : "";

	/* pending while the thread hashes; the verdict once it is done, and kept */
	CASE("pending-then-verdict")
	{
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_pending, "the first ask was not pending");
		CHECK(threads_started == 1, "no thread hashed the file");
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_pending, "a running thread's file was answered");
		CHECK(threads_started == 1, "a second thread started while one ran");
		thread_finish();
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_yes, "a stock map's content was not one");
		CHECK(hashes_remembered == 1, "the file's hash was not remembered");
		CHECK(fake_known.content_known, "the file's content was not kept");
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_yes, "the answer was not kept");
		CHECK(threads_started == 1, "the file was hashed again");
		return 0;
	}
	/* another map's content is not a stock map's */
	CASE("not-stock")
	{
		fake_stock = FALSE;
		map_share_map_stock_check(MAP);
		thread_finish();
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_no, "a community map was taken for a stock map");
		return 0;
	}
	/* a file that cannot be read is not a stock map's, and is not read again */
	CASE("unreadable")
	{
		fake_readable = FALSE;
		map_share_map_stock_check(MAP);
		thread_finish();
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_no, "an unreadable file was not answered no");
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_no, "an unreadable file's answer changed");
		CHECK(threads_started == 1, "an unreadable file was read again");
		fake_exists = FALSE;
		CHECK(map_share_map_stock_check("maps/gone.map") == _map_share_stock_no, "a missing file was not no");
		CHECK(threads_started == 1, "a missing file was read");
		return 0;
	}
	/* content already known from the catalog answers at once */
	CASE("known-content")
	{
		fake_known_found = TRUE;
		strcpy(fake_known_path, MAP);
		fake_known.content_known = TRUE;
		memset(fake_known.content, 0x5A, sizeof(fake_known.content));
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_yes, "known content was not answered at once");
		CHECK(threads_started == 0, "a file of known content was read");
		return 0;
	}
	/* a file written since is hashed again */
	CASE("changed-file")
	{
		map_share_map_stock_check(MAP);
		thread_finish();
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_yes, "the first verdict was wrong");
		fake_known_found = FALSE;
		fake_modified = 78;
		fake_stock = FALSE;
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_pending, "a changed file kept its old answer");
		CHECK(threads_started == 2, "a changed file was not hashed again");
		thread_finish();
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_no, "a changed file's new verdict was wrong");
		return 0;
	}
	/* one file at a time: another path waits for the thread, then gets its own */
	CASE("one-at-a-time")
	{
		map_share_map_stock_check(MAP);
		CHECK(map_share_map_stock_check("maps/other.map") == _map_share_stock_pending, "another file was answered");
		CHECK(threads_started == 1, "two threads ran at once");
		thread_finish();
		CHECK(map_share_map_stock_check("maps/other.map") == _map_share_stock_pending,
			"another file took the first file's answer");
		CHECK(threads_started == 2, "the other file was not hashed");
		return 0;
	}
	/* no thread to be had: no, never a wait forever */
	CASE("no-thread")
	{
		fake_threads = FALSE;
		CHECK(map_share_map_stock_check(MAP) == _map_share_stock_no, "a failed thread start was not no");
		CHECK(map_share_files_globals.stock_thread == NULL, "a failed thread start left a thread");
		return 0;
	}
	return 2;
}
