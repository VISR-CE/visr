/* The present stall watchdog's evidence path (host_present_stall.c -> host_crash_log_thread in host_crash.c), with
the real frame walk and log writer. tools/test_present_stall.py extracts those from host_crash.c into
present_stall_log_extract.inc, so this probe runs the shipping code, not a copy.
Bug class: stall evidence that never reaches a collected file (raw stderr with no stderr.log), or a game thread
backtrace that stops at the guest's arena stack. Checks: frames land in the crash log's file descriptor, a walk
starting on one stack follows the frame records onto another, and a real signal handler on an alternate signal
stack logs the interrupted thread's frames. */
#include <fcntl.h>
#include <mach/mach.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ucontext.h>
#include <unistd.h>

#include "test_tmpdir.h"

/* host_crash.c's guest lookups: nothing here is guest code */
static uintptr_t host_arena;
static int guest_code_contains(uintptr_t address)
{
	(void)address;
	return 0;
}
static const char *guest_symbol(uint32_t address, int return_address, uint32_t *offset)
{
	(void)address;
	(void)return_address;
	(void)offset;
	return NULL;
}

#include "present_stall_log_extract.inc"

static int failures;

#define CHECK(condition) \
	do \
	{ \
		if (!(condition)) \
		{ \
			printf("present_stall_log_probe: line %d: %s\n", __LINE__, #condition); \
			failures++; \
		} \
	} while (0)

static char folder[PATH_MAX];
static char path[PATH_MAX];
static char contents[65536];

/* empties the log file and points the crash log at it */
static void log_open(void)
{
	if (log_descriptor >= 0)
		close(log_descriptor);
	log_descriptor = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
}

static const char *log_read(void)
{
	ssize_t got = pread(log_descriptor, contents, sizeof(contents) - 1, 0);
	contents[got > 0 ? got : 0] = 0;
	return contents;
}

static int frame_lines(const char *text, const char *label)
{
	int count = 0;
	char prefix[128];

	snprintf(prefix, sizeof(prefix), "%s frame ", label);
	for (const char *at = strstr(text, prefix); at; at = strstr(at + 1, prefix))
		count++;
	return count;
}

static void stall_frames(int number, siginfo_t *info, void *context)
{
	(void)number;
	(void)info;
	host_crash_log_thread("present stall: main thread", context);
}

int main(void)
{
#if defined(__aarch64__)
	char const *made = test_mkdtemp(folder, sizeof(folder), "present-stall-log-probe");
	CHECK(made != NULL);
	if (!made)
		return 1;
	snprintf(path, sizeof(path), "%s/stall.log", folder);

	/* a game thread stopped in guest code: its frame pointer is on the arena stack, whose first record
	leads back to the host stack that entered the guest */
	{
		static uintptr_t arena_stack[8] __attribute__((aligned(16)));
		static uintptr_t host_stack[8] __attribute__((aligned(16)));
		_STRUCT_MCONTEXT64 machine = {0};
		ucontext_t user = {0};

		host_stack[0] = (uintptr_t)&host_stack[4];   /* the outermost host frame ends the chain */
		host_stack[1] = 0x2222;
		host_stack[4] = 0;
		host_stack[5] = 0;
		arena_stack[0] = (uintptr_t)&host_stack[0];
		arena_stack[1] = 0x1111;
		machine.__ss.__pc = 0xaaaa;
		machine.__ss.__fp = (uintptr_t)&arena_stack[0];
		user.uc_mcontext = &machine;

		log_open();
		host_crash_log_thread("present stall: game thread", &user);
		const char *text = log_read();
		CHECK(strstr(text, "present stall: game thread frame 0: 0x000000000000aaaa\n") != NULL);
		CHECK(strstr(text, "present stall: game thread frame 1: 0x0000000000001111\n") != NULL);
		CHECK(strstr(text, "present stall: game thread frame 2: 0x0000000000002222\n") != NULL);
		CHECK(frame_lines(text, "present stall: game thread") == 3);
	}

	/* the watchdog's signal on an alternate stack (SA_ONSTACK, as host_present_stall.c installs it): the
	handler walks the interrupted thread, not its own stack, and the frames reach the file */
	{
		stack_t alternate = {0};
		struct sigaction action = {0};

		alternate.ss_size = 64 * 1024;
		alternate.ss_sp = malloc(alternate.ss_size);
		CHECK(sigaltstack(&alternate, NULL) == 0);
		action.sa_sigaction = stall_frames;
		action.sa_flags = SA_SIGINFO | SA_ONSTACK;
		sigemptyset(&action.sa_mask);
		CHECK(sigaction(SIGUSR2, &action, NULL) == 0);

		log_open();
		raise(SIGUSR2);
		const char *text = log_read();
		CHECK(strstr(text, "present stall: main thread frame 0: 0x") != NULL);
		CHECK(frame_lines(text, "present stall: main thread") >= 2);
	}

	close(log_descriptor);
#endif
	if (failures)
		return 1;
	printf("present_stall_log_probe: ok\n");
	return 0;
}
