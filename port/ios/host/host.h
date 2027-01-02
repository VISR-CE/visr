/*
HOST.H

Services provided by the native iOS host. See
port/ios/README.md for the overall design and
port/runtime/include/halo_guest_abi.h for the guest contract.
*/

#ifndef __HALO_NATIVE_HOST_H
#define __HALO_NATIVE_HOST_H

#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>

#include "halo_guest_abi.h"

/* host_sdl.c: the iOS/iPadOS host supports portrait display shapes. */
int host_display_supports_portrait(void);

/* ---------- logging */

void host_logf(int priority, const char *format, ...) __attribute__((format(printf, 2, 3)));
/* one line (no newline) into ios-runtime.log alone: host_log_file.c, which bounds the file */
void host_log_file_line(const char *text);
/* around a name, a join code or a link in host_logf's format ("found " HOST_LOG_PRIVATE): the copy of the log
that SEND LOG uploads leaves it out (host_log_redact.c), and keeps the rest of the line. The control character
tells the mark's end from a bracket in the text; a mark without its end takes the rest of its line along */
#define HOST_LOG_PRIVATE_OPEN "[private "
#define HOST_LOG_PRIVATE_CLOSE "\x1f]"
#define HOST_LOG_PRIVATE HOST_LOG_PRIVATE_OPEN "%s" HOST_LOG_PRIVATE_CLOSE
/* a failure: the domain and the code, which the sent copy keeps, then the system's own words, which can quote a file, a
disk or an account: host_logf(HOST_LOG_WARN, "not saved: " HOST_LOG_FAILURE, HOST_LOG_FAILURE_OF(error)) */
#define HOST_LOG_FAILURE "%s %ld " HOST_LOG_PRIVATE
#define HOST_LOG_FAILURE_OF(error) \
	(error).domain.UTF8String ?: "no error given", (long)(error).code, (error).localizedDescription.UTF8String ?: ""
/* a printf format without the marks, for text the player sees */
void host_log_plain_format(const char *format, char *plain, size_t size);
#define HOST_LOG_INFO 4
#define HOST_LOG_WARN 5
#define HOST_LOG_ERROR 6
/* guest services also used inside the host (host_main.c) */
void host_exit(int code) __attribute__((noreturn));
/* the same from a block on the main queue or a notification, unless the app is leaving already: the exit's waits can run
the main run loop, and the exit steps run once only (returns only when an exit is under way) */
void host_exit_once(int code);
/* ends the game as when the player closes its window: the game is asked to quit, and what a quit saves is saved (Mac and
Vision Pro, any thread; `why` is for the log) */
void host_game_quit(const char *why);
int host_errno(void);

/* logs, shows the message to the player and terminates: for a stop the player
should read (no game data, a device that cannot run the game) */
void host_fatal(const char *format, ...) __attribute__((format(printf, 1, 2), noreturn));
/* host_fatal with the catalog's text in the box (halo_player_text.h), and what happened in English, printf's way, in
the log: the text comes with what it was filled with, so the log's copy of the box is private */
#define host_fatal_text(shown, ...) \
	(host_logf(HOST_LOG_ERROR, __VA_ARGS__), host_fatal(HOST_LOG_PRIVATE, shown))
/* a bug: logs the message and the stack, its guest frames named, then crashes
natively, the message packed into the crash report's registers (host_crash.c) */
void host_crash(const char *format, ...) __attribute__((format(printf, 1, 2), noreturn));

/* ---------- guest memory (host_memory.c)

All guest pointers are 32-bit offsets into an aligned native arena. The host
reserves the Xbox window and signed image aliases at startup and allocates
other guest memory from that arena. Native pointers remain 64-bit. */

/* reserves the fixed ranges; returns 0 on success */
int host_memory_initialize(uint32_t image_base, uint32_t image_size);
/* Reserves the arena before main, while the address space is emptiest; host_memory_initialize adopts it. */
void host_memory_reserve_early(uint32_t image_base, uint32_t image_size);
/* page-granular allocations within the guest arena; NULL on failure */
void *host_low_map(size_t size, int protection);
void host_low_unmap(void *address, size_t size);
/* 1 if [address, address + size) was handed out by host_low_map or is one of
the fixed ranges */
int host_low_owns(uintptr_t address, size_t size);
/* the guest's mmap/munmap/mprotect/madvise/mremap (host_syscall.c) */
long host_guest_mmap(uint64_t address, uint64_t size, int protection, int flags, int fd, int64_t offset);
long host_guest_munmap(uint64_t address, uint64_t size);
long host_guest_mprotect(uint64_t address, uint64_t size, int protection);

/* ---------- the guest image (host_loader.c) */

struct host_guest_image
{
	const struct halo_guest_header *header;
	uint32_t base, end;
};

extern struct host_guest_image host_image;

/* aliases the embedded signed image into the arena; returns 0 on success */
int host_load_image(const void *elf, size_t size);

/* ---------- entering guest code (host_thread.c) */

/* calls the guest function at address with up to four 32-bit arguments on
this thread, which must have been made by host_native_thread_create (giving
the thread a guest struct pthread first if it has none); returns the
guest's w0 */
uint32_t host_call_guest(uint32_t function, uint32_t a, uint32_t b, uint32_t c, uint32_t d);
/* starts a thread running function(argument) with its stack in guest
memory, so that it can call guest code; the stack is freed after it exits.
Returns 0 or an errno value */
int host_native_thread_create(void *(*function)(void *), void *argument, size_t stack_size);
/* Puts the calling thread in the game thread's class (QOS_CLASS_USER_INTERACTIVE);
returns 0 on success. The game thread and the guest audio mixing worker both use it. */
int host_thread_interactive(void);
/* runs the guest's __guest_start on the calling thread (one made by
host_native_thread_create); does not return */
void host_run_guest_main(uint32_t boot) __attribute__((noreturn));

/* ---------- debugging (host_debug.c) */

void host_debug_thread_started(void);
void host_debug_thread_exited(void);
/* config.toml's debug.sample_seconds: seconds between samples of the guest
threads, as text */
void host_debug_start_sampler(const char *setting);

/* ---------- import table (host_imports.c) */

/* the host function for an import name, or NULL */
void *host_resolve_import(const char *name);

#endif
