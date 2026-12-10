#include "host_present_stall.h"
#include "present_stall.h"
#include "host_config.h"
#include "ios_host.h"
#include <dispatch/dispatch.h>
#include <execinfo.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

void platform_log(const char *format, ...) __attribute__((format(printf, 1, 2)));
int host_benchmark_offscreen_active(void);

#define STALL_SIGNAL SIGUSR2
#define STALL_CHECK_NS (500ull * 1000 * 1000)

static _Atomic uint64_t last_present;
static pthread_t game_thread, main_thread;
static _Atomic int main_known;   /* set once the main queue has run note_main */
static dispatch_source_t timer;
static struct present_stall state;   /* a dispatch source runs its handler serially */
static uint64_t limit_ns;

static uint64_t now_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

void host_present_stall_note(void) {
    atomic_store_explicit(&last_present, now_ns(), memory_order_relaxed);
}

/* async-signal-safe: write(2) and backtrace_symbols_fd only */
static void say(const char *text) { (void)!write(STDERR_FILENO, text, strlen(text)); }

static void stall_backtrace(int number) {
    (void)number;
    void *frames[64];
    int count = backtrace(frames, 64);
    say(pthread_equal(pthread_self(), game_thread) ? "present stall: game thread backtrace:\n"
                                                   : "present stall: main thread backtrace:\n");
    backtrace_symbols_fd(frames, count, STDERR_FILENO);
}

static void note_main(void *context) {
    (void)context;
    main_thread = pthread_self();
    atomic_store(&main_known, 1);
}

static void check(void *context) {
    (void)context;
    int quiet = host_lifecycle_in_background() || host_benchmark_offscreen_active();
    uint64_t last = atomic_load_explicit(&last_present, memory_order_relaxed);
    uint64_t stalled = present_stall_check(&state, now_ns(), last, quiet, limit_ns);
    if (!stalled) return;
    platform_log("present stall: no frame presented for %llu ms in the foreground",
                 (unsigned long long)(stalled / 1000000));
    pthread_kill(game_thread, STALL_SIGNAL);
    if (atomic_load(&main_known)) pthread_kill(main_thread, STALL_SIGNAL);
}

void host_present_stall_install(void) {
    long ms = host_config_integer("debug.present_stall_ms", 2000);
    if (ms <= 0 || timer) return;
    limit_ns = (uint64_t)ms * 1000000ull;
    game_thread = pthread_self();
    dispatch_async_f(dispatch_get_main_queue(), NULL, note_main);
    struct sigaction action;
    memset(&action, 0, sizeof(action));
    action.sa_handler = stall_backtrace;
    action.sa_flags = SA_RESTART;
    sigemptyset(&action.sa_mask);
    sigaction(STALL_SIGNAL, &action, NULL);
    timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0,
                                   dispatch_get_global_queue(QOS_CLASS_UTILITY, 0));
    if (!timer) return;
    dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, (int64_t)STALL_CHECK_NS),
                              STALL_CHECK_NS, STALL_CHECK_NS / 10);
    dispatch_set_context(timer, NULL);
    dispatch_source_set_event_handler_f(timer, check);
    dispatch_resume(timer);
}
