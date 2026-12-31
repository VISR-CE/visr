/*
PLATFORM.H

Shared internals of the Linux platform layer, which implements the Xbox SDK
(XAPI, Direct3D 8, DirectSound, XNet, ...) and MSVC runtime interfaces that
the game calls. Files including this header are compiled with the game's
ABI and see the XDK declarations, so every definition is type-checked
against the SDK prototype it replaces.
*/

#ifndef __HALO_LINUX_PLATFORM_H
#define __HALO_LINUX_PLATFORM_H

/* The host's own declarations come first. The XDK's Winsock names and
types (select, fd_set, timeval, ...) are then moved out of glibc's way while
the SDK headers are read, exactly as game code sees them. */
#include <pthread.h>
#include "memory_watch_page.h"
#include <stdlib.h>
#include <sys/select.h>
#include <sys/time.h>
#include <time.h>

/* as cseries_windows.h does, so xtl.h also declares the debug keyboard */
#define DEBUG_KEYBOARD
#include "halo_linux_winsock_names.h"
#include <xtl.h>
#include <xbdm.h>
#include <d3d8perf.h>
#define HALO_LINUX_WINSOCK_NAMES_UNDEFINE
#include "halo_linux_winsock_names.h"
#undef HALO_LINUX_WINSOCK_NAMES_UNDEFINE

/* ---------- logging */

#include "../../runtime/include/host_log_private.h"

/* prints "halo-linux: <message>" to stderr */
void platform_log(const char *format, ...) __attribute__((format(printf, 1, 2)));

/* reports an SDK entry point the Linux port does not implement, once per
name; the caller then behaves as a failing or empty call */
void platform_unimplemented(const char *name);

#define PLATFORM_UNIMPLEMENTED() platform_unimplemented(__func__)

/* ---------- errors */

/* translate errno into a Win32 error code and store it as GetLastError() */
DWORD platform_set_last_error_from_errno(int error_number);

/* ---------- handles */

enum platform_handle_type
{
	_platform_handle_file = 1,
	_platform_handle_event,
	_platform_handle_mutex,
	_platform_handle_thread,
	_platform_handle_find,
	_platform_handle_signature,
	_platform_handle_other,
};

/* a thread blocked on a handle, for debug.fixed_timestep's load barrier
(xbox_kernel.c): signaling the handle marks its waiters busy at once */
struct platform_waiter
{
	struct platform_waiter *next;
	BOOL parked;
};

/* Every HANDLE the layer returns points at one of these. Waitable objects
(events, mutexes, threads) share the embedded lock and condition. */
struct platform_handle
{
	unsigned long signature;
	long type;
	pthread_mutex_t lock;
	pthread_cond_t condition;
	BOOL signaled;
	BOOL manual_reset;
	/* game worker threads waiting on this handle (debug.fixed_timestep) */
	struct platform_waiter *waiters;
	/* mutexes */
	pthread_t owner;
	long recursion;
	/* type specific data */
	void *data;
	void (*destroy)(struct platform_handle *handle);
};

struct platform_handle *platform_handle_new(long type, void *data,
	void (*destroy)(struct platform_handle *handle));
/* returns NULL (and sets ERROR_INVALID_HANDLE) unless handle has this type */
struct platform_handle *platform_handle_get(HANDLE handle, long type);
/* marks a waitable handle signaled and wakes waiters */
void platform_handle_signal(struct platform_handle *handle);

/* ---------- asynchronous procedure calls (ReadFileEx completions) */

typedef void (*platform_apc_routine)(void *context0, void *context1, void *context2);
/* queue a routine for the calling thread's next alertable wait */
void platform_queue_apc(platform_apc_routine routine, void *context0, void *context1, void *context2);
/* run the calling thread's queued routines; returns how many ran */
long platform_run_apcs(void);

/* ---------- paths */

/* Translate an Xbox path (d:\maps\a10.map, t:\..., u:\..., z:\...) into a
host path below the data root. Components are matched case-insensitively
against what exists on disk, as the Xbox file system is case-insensitive. */
void platform_translate_path(const char *xbox_path, char *host_path, unsigned long host_path_size);
const char *platform_data_root(void);
/* the Halo Custom Edition install the Xbox drive h:\ is (paths.custom_edition),
or "" when none is set or it has no maps folder */
const char *platform_custom_edition_root(void);
/* on the desktop, when the data root has no maps folder: offers to copy it
out of an Xbox disc image into destination (sdl_platform.c), and quits if
the player declines; nonzero once destination has one */
BOOL platform_offer_game_data(const char *destination);
const char *platform_save_root(void);

/* ---------- contiguous ("physical") memory

The Xbox maps physical memory at virtual 0x80000000 + P. The layer reserves
that window at start-up and hands out page-granular blocks from it, so the
physical/virtual arithmetic the game and Direct3D rely on keeps working. */

#define PLATFORM_CONTIGUOUS_BASE 0x80000000UL
#if defined(HALO_ANDROID) || defined(HALO_ILP32)
/* 128 MB, a development kit's: Android's guest image is linked just above
the window (port/android/include/halo_android_abi.h), and so is the iOS
guest's (port/ios/guest.ld, at 0x88000000) */
#define PLATFORM_CONTIGUOUS_SIZE 0x08000000UL
#else
/* 512 MB on the desktop builds, whose caches outgrow the Xbox's (Custom
Edition maps' textures and geometry: halo_port_capacity.h). Its pages are
backed as they are used. port/windows/src/win32_memory_watch.c has the
same size. */
#define PLATFORM_CONTIGUOUS_SIZE 0x20000000UL
#endif
#define PLATFORM_ANY_PHYSICAL_ADDRESS 0xffffffffUL

/* returns NULL on failure; physical_address places the block exactly */
void *platform_contiguous_alloc(unsigned long size, unsigned long alignment,
	unsigned long physical_address, DWORD protect);
void platform_contiguous_free(void *address);
BOOL platform_is_contiguous(const void *address);
#define PLATFORM_PHYSICAL_TO_VIRTUAL(physical) ((void *)((unsigned long)(physical) | PLATFORM_CONTIGUOUS_BASE))
#define PLATFORM_VIRTUAL_TO_PHYSICAL(address) ((unsigned long)(address) & ~PLATFORM_CONTIGUOUS_BASE)

/* The window Halo Custom Edition tag data are linked to (0x40440000):
reserved at start-up when the game.custom_edition setting is on, else NULL
(also declared for the game in halo_linux_source_fixups.h). */
void *halo_custom_edition_tag_cache(void);
/* which textures hold their channels where Halo PC keeps them
(xbox_textures.c; also declared for the game there) */
void halo_custom_edition_texels_channels(const void *texels, unsigned char channel_order);
void halo_custom_edition_texels_forget(void);
/* how many times a memory warning trimmed the textures (xbox_textures.c) */
unsigned long halo_texture_memory_trims(void);

/* ---------- guest memory write tracking (memory_watch.c)

Pages of the contiguous window that the renderer has cached (textures) are
write-protected; the first write marks them written and unprotects them.
Page generations let a cache entry tell whether any of its pages changed
since it was built. */

void memory_watch_initialize(void);
/* the tracker's page size (memory_watch_page.h): the smallest range whose
writes it tells apart. Ranges that share a page share a generation. */
unsigned long memory_watch_page_size(void);
#if defined(__linux__) && !defined(HALO_ANDROID) && !defined(HALO_ARM64_GUEST) && !defined(HALO_ILP32)
void memory_watch_begin_frame(void);
#endif
void memory_watch_protect(unsigned long address, unsigned long size);
/* newest write generation of any page in the range */
unsigned long memory_watch_generation(unsigned long address, unsigned long size);
/* changes whenever any page's generation does: while it stays the same, so
do all generations */
unsigned long memory_watch_serial(void);
/* call before the host itself (read(), the kernel) writes into the range */
void memory_watch_prepare_write(void *address, unsigned long size);
/* the range was remapped or reprotected: treat it as written and unwatched */
void memory_watch_forget(void *address, unsigned long size);

/* ---------- time */

/* 100 ns intervals since 1601-01-01, as FILETIME uses */
void platform_unix_time_to_filetime(unsigned long seconds, unsigned long nanoseconds, FILETIME *file_time);
void platform_filetime_to_unix_time(const FILETIME *file_time, unsigned long *seconds, unsigned long *nanoseconds);

/* debug.fixed_timestep: the clocks below read a frame counter that
D3DDevice_Present advances (halo_virtual_clock.h) */
int platform_fixed_timestep(void);
/* inside the game's hold of a frame that waits on the vertical blank (d3d8_device.c; frame_hold.h) */
int halo_frame_holding(void);
/* whether the launch decided on the fixed timestep, which platform_clock_realtime
can take onto real time for a while */
int platform_fixed_timestep_launch(void);
void platform_clock_realtime(int on);
/* the real clock in milliseconds, which goes on while the app is in the
background where the game's (GetTickCount) stands still (xbox_kernel.c) */
unsigned long platform_real_milliseconds(void);
unsigned long platform_clock_frames(void);
/* debug.menu_ready_shot: save the next presented frame as frameNNNNN-ready.png
(d3d8_device.c); taken says it has been written */
void platform_ready_screenshot_request(void);
/* the same, saved as frameNNNNN-<name>.png (debug.menu_sequence) */
void platform_ready_screenshot_request_named(const char *name);
int platform_ready_screenshot_taken(void);
/* debug.test_input "focus:LABEL": the text of the focused menu row as its widget draws it (ASCII), 1 when there is one
(menu_functions.c) */
int menu_test_focus_text(char *text, int size);
/* a screen is up for local player 0 or a game runs (the scripted input's clock begins then: test_focus_walk.h) */
int menu_test_screen_ready(void);
int menu_test_game_ready(void);
int menu_test_network_ready(void);
/* the scripted input's clock began at `began_frame` (test_focus_walk.h): debug.exit_after then lasts at least 30 frames a second from there,
whatever the host's speed, and both its deadlines move out by what the script waited */
void platform_exit_after_script_began(unsigned long began_frame);
/* debug.benchmark_window_shot: one capture of the first frame after a benchmark window's timer stops */
void platform_benchmark_window_shot_request(void);
void platform_clock_frame(void);
/* a main loop pass that presented nothing: with debug.fixed_timestep, the
clock moves a frame anyway (xbox_kernel.c) */
void platform_clock_unpresented_frame(void);
/* with debug.fixed_timestep: wait until no game worker thread (made by
CreateThread) is running or about to run, so a load takes the same number
of frames every run */
void platform_quiescence_wait(void);
/* game code's time() (halo_linux_source_fixups.h) */
time_t halo_platform_time(time_t *timer);

#endif
