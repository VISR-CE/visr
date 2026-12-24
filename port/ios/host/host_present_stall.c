#include "host_present_stall.h"
#include <TargetConditionals.h>

#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_VISION

#include "present_stall.h"
#include "host.h"
#include "host_benchmark.h"
#include "host_config.h"
#include "host_crash.h"
#include "ios_host.h"
#include <dispatch/dispatch.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <string.h>
#include <time.h>

/* the crash handler's SIGUSR2 is free: host_crash.c installs only fatal signals */
#define PRESENT_STALL_SIGNAL SIGUSR2

static _Atomic uint64_t last_present;
static _Atomic uint32_t present_count;   /* the run of regular presents (present_stall_count) */
static _Atomic int steady;   /* the guest's VISR_PRESENT_STEADY hint */
static pthread_t game_thread, main_thread;
static _Atomic int main_known;   /* set once the main queue has run note_main */
static dispatch_source_t timer;
static struct present_stall state;   /* a dispatch source runs its handler serially */
static uint64_t limit_ns;

static uint64_t now_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

void host_present_stall_note(void)
{
    uint64_t now = now_ns();
    uint64_t previous = atomic_exchange_explicit(&last_present, now, memory_order_relaxed);
    uint32_t count = atomic_load_explicit(&present_count, memory_order_relaxed);
    /* a compare-and-swap, so a reset from host_present_stall_steady between the load and the store is
       not overwritten: the loop retries from 0 */
    while (!atomic_compare_exchange_weak_explicit(&present_count, &count,
                                                  present_stall_count(previous, now, count, limit_ns),
                                                  memory_order_relaxed, memory_order_relaxed)) {
    }
}

void host_present_stall_steady(int value)
{
    atomic_store(&steady, value != 0);
    /* a map load or movie restarts the run, so the watchdog stays disarmed until presents are regular
       again; menus and pause do not end it */
    if (!value) atomic_store_explicit(&present_count, 0, memory_order_relaxed);
}

/* runs on the interrupted thread, on its signal stack: the frames go to ios-runtime.log */
static void stall_frames(int number, siginfo_t *info, void *context)
{
    (void)number;
    (void)info;
    if (!pthread_equal(pthread_self(), game_thread))
        host_crash_log_thread("present stall: main thread", context);
    else if (atomic_load(&main_known) && pthread_equal(game_thread, main_thread))
        host_crash_log_thread("present stall: game thread (the main thread)", context);
    else
        host_crash_log_thread("present stall: game thread", context);
}

static void note_main(void *context)
{
    (void)context;
    main_thread = pthread_self();
    atomic_store(&main_known, 1);
}

static void check(void *context)
{
    (void)context;
    int armed = present_stall_armed(atomic_load(&steady),
                                    atomic_load_explicit(&present_count, memory_order_relaxed));
    /* (a background hold is quiet only while it is a real one) */
    int quiet = !armed || (host_lifecycle_in_background() && !host_lifecycle_held_on_screen())
        || host_benchmark_offscreen_active();
    uint64_t last = atomic_load_explicit(&last_present, memory_order_relaxed);
    uint64_t stalled = present_stall_check(&state, now_ns(), last, quiet, limit_ns);
    if (!stalled) return;
    host_logf(HOST_LOG_INFO, "present stall: no frame presented for %llu ms",
              (unsigned long long)(stalled / 1000000));
    pthread_kill(game_thread, PRESENT_STALL_SIGNAL);
    if (atomic_load(&main_known) && !pthread_equal(main_thread, game_thread))
        pthread_kill(main_thread, PRESENT_STALL_SIGNAL);
}

void host_present_stall_install(void)
{
    long ms = host_config_integer("debug.present_stall_ms", 2000);
    if (ms <= 0 || timer) return;
    limit_ns = (uint64_t)ms * 1000000ull;
    game_thread = pthread_self();
    if (pthread_main_np()) note_main(NULL);
    else dispatch_async_f(dispatch_get_main_queue(), NULL, note_main);
    struct sigaction action;
    memset(&action, 0, sizeof(action));
    action.sa_sigaction = stall_frames;
    action.sa_flags = SA_SIGINFO | SA_ONSTACK | SA_RESTART;
    sigemptyset(&action.sa_mask);
    sigaction(PRESENT_STALL_SIGNAL, &action, NULL);
    timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0,
                                   dispatch_get_global_queue(QOS_CLASS_UTILITY, 0));
    if (!timer) return;
    dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, (int64_t)PRESENT_STALL_CHECK_NS),
                              PRESENT_STALL_CHECK_NS, PRESENT_STALL_CHECK_NS / 10);
    dispatch_set_context(timer, NULL);
    dispatch_source_set_event_handler_f(timer, check);
    dispatch_resume(timer);
}

#else

void host_present_stall_install(void) {}
void host_present_stall_note(void) {}
void host_present_stall_steady(int steady) { (void)steady; }

#endif
