/* The once-a-poll main-thread work (host_external_poll) runs just before the controller read, so a busy main thread
must not hold the game thread there. Compiles the real host_external_poll and drives it off main: only the first poll
and a poll that was asked to wait may block; the rest are queued, never two at once. The frame's output commit follows the same rule (external_commit_due). */
#include "test_wait.h"
#include "host_main_thread.h"
#include <CoreFoundation/CoreFoundation.h>
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <unistd.h>

static atomic_int poll_waits = 1, polls, waited_polls, report_due;
/* fake: the game thread is on, the only case where the poll can wait for main */
int host_game_thread_enabled(void) { return 1; }
static void host_external_poll_main(int between_frames) {
    assert(host_on_main_thread());
    atomic_fetch_add(&polls, 1);
    if (between_frames) { atomic_fetch_add(&waited_polls, 1); atomic_store(&report_due, 0); }
    else if (atomic_load(&report_due)) atomic_store(&poll_waits, 1);
}
static atomic_int commit_work, commit_checks;
static int external_commit_due_main(void) {
    assert(host_on_main_thread());
    atomic_fetch_add(&commit_checks, 1);
    return atomic_load(&commit_work);
}
#include "external_poll_under_test.inc"

static void drain_main(void) { host_main_sync(^{}); }
static unsigned waits(void) {
    struct host_main_sync_waits taken;
    host_main_sync_take(&taken);
    return (unsigned)taken.count;
}
static dispatch_semaphore_t main_held, release_main;

static void hold_main(void) {
    host_main_async(^{
        dispatch_semaphore_signal(main_held);
        assert(!dispatch_semaphore_wait(release_main, TEST_WAIT_SEMAPHORE_TIMEOUT));
    });
    assert(!dispatch_semaphore_wait(main_held, TEST_WAIT_SEMAPHORE_TIMEOUT));
}
/* the frame's output commit asks main whether it has work, and only a yes makes a later frame commit */
static void commit_checks_run(void) {
    (void)waits();
    assert(external_commit_due());
    hold_main();
    for (int i = 0; i < 100; i++) assert(!external_commit_due());
    assert(waits() == 0 && atomic_load(&commit_checks) == 0);
    dispatch_semaphore_signal(release_main);
    drain_main();
    assert(atomic_load(&commit_checks) == 1);
    atomic_store(&commit_work, 1);
    assert(!external_commit_due());
    drain_main();
    assert(external_commit_due());
    atomic_store(&commit_work, 0);
    assert(!external_commit_due());
    drain_main();
    assert(!external_commit_due());
    drain_main();
    (void)waits();
}

static void *game_thread(void *context) {
    (void)context;
    /* the first poll has run when it returns: the frame after it reads what it published */
    host_external_poll();
    assert(atomic_load(&waited_polls) == 1 && waits() == 1);

    /* main is held: polls return without waiting, and only one is queued */
    hold_main();
    for (int i = 0; i < 100; i++) host_external_poll();
    assert(waits() == 0);
    assert(atomic_load(&polls) == 1);
    dispatch_semaphore_signal(release_main);
    drain_main();
    assert(atomic_load(&polls) == 2 && atomic_load(&waited_polls) == 1);

    /* later polls still run, one for each that main keeps up with */
    for (int i = 0; i < 10; i++) { host_external_poll(); drain_main(); }
    assert(atomic_load(&polls) == 12 && atomic_load(&waited_polls) == 1);
    (void)waits();

    /* a queued poll that finds a layout due makes the next poll wait, once */
    atomic_store(&report_due, 1);
    host_external_poll();
    assert(waits() == 0);
    drain_main();
    (void)waits();
    host_external_poll();
    assert(waits() == 1 && atomic_load(&waited_polls) == 2 && !atomic_load(&report_due));
    host_external_poll();
    assert(waits() == 0);
    drain_main();
    assert(atomic_load(&waited_polls) == 2);
    commit_checks_run();
    host_main_async(^{ CFRunLoopStop(CFRunLoopGetMain()); });
    return NULL;
}
int main(void) {
    alarm(TEST_WAIT_WATCHDOG_SECONDS);
    main_held = dispatch_semaphore_create(0);
    release_main = dispatch_semaphore_create(0);
    pthread_t thread;
    assert(!pthread_create(&thread, NULL, game_thread, NULL));
    CFRunLoopRun();
    assert(!pthread_join(thread, NULL));
    puts("external poll: no wait on main in a steady frame, one queued at most, a due layout waits once");
    return 0;
}
