/* Exercise the production wait and hold routing without UIKit or an app. */
#include "test_wait.h"
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

static _Atomic unsigned waits;
static int observed_wait(pthread_cond_t *condition, pthread_mutex_t *mutex, const struct timespec *deadline)
{
    atomic_fetch_add(&waits, 1);
    return pthread_cond_timedwait(condition, mutex, deadline);
}
#define pthread_cond_timedwait observed_wait
#include "host_lifecycle_state.h"
#include "host_lifecycle_wait.h"
#undef pthread_cond_timedwait

static struct host_lifecycle_wait foreground_wait = HOST_LIFECYCLE_WAIT_INIT;
static _Atomic int backgrounded, returned;
static int threaded = 1;
static _Thread_local int on_main;
static unsigned spins;
static int host_game_thread_enabled(void) { return threaded; }
static int host_on_main_thread(void) { return on_main; }
#define kCFRunLoopDefaultMode 0
#define true 1
static void CFRunLoopRunInMode(int mode, double seconds, int once)
{
    assert(mode == 0 && seconds == 0.1 && once == 1);
    spins++;
    atomic_store(&backgrounded, 0);
}
#include "game_thread_lifecycle.inc"

static void pause_briefly(void)
{
    struct timespec delay = {0, 1000000};
    nanosleep(&delay, NULL);
}
static void wait_for(unsigned count)
{
    assert(TEST_WAIT_UNTIL(atomic_load(&waits) >= count));
}
/* the work a hold does before it waits (the encode queue's drain): counted, with the background flag it saw */
static _Atomic unsigned befores, befores_in_background;
static _Atomic int before_had_lock;
static void before_waiting(void)
{
    if (!pthread_mutex_trylock(&foreground_wait.mutex)) pthread_mutex_unlock(&foreground_wait.mutex);
    else atomic_store(&before_had_lock, 1);
    atomic_fetch_add(&befores, 1);
    if (atomic_load(&backgrounded)) atomic_fetch_add(&befores_in_background, 1);
}
static void *hold_with_drain(void *unused)
{
    (void)unused;
    host_lifecycle_hold(before_waiting);
    atomic_fetch_add(&returned, 1);
    return NULL;
}
static void *hold(void *unused)
{
    (void)unused;
    host_lifecycle_hold(NULL);
    atomic_fetch_add(&returned, 1);
    return NULL;
}

/* The decision (host_lifecycle_state.h). Bug class: "in the background" kept as a pair of one-time notifications, so a
   lost or misdirected one leaves the game held on screen, or drawing in the background. Each step is an event with
   what UIKit says then, and what must come of it. */
enum { RECHECK = HOST_LIFECYCLE_RECHECK, BACK = HOST_LIFECYCLE_GAME_BACKGROUND, FORE = HOST_LIFECYCLE_GAME_FOREGROUND };
enum { NONE = HOST_LIFECYCLE_SCENE_UNKNOWN, BG = HOST_LIFECYCLE_SCENE_BACKGROUND, INACTIVE = HOST_LIFECYCLE_SCENE_INACTIVE,
       ACTIVE = HOST_LIFECYCLE_SCENE_ACTIVE };
enum { NO_LAYER = HOST_LIFECYCLE_LAYER_NONE, PAUSED = HOST_LIFECYCLE_LAYER_PAUSED, LIVE = HOST_LIFECYCLE_LAYER_LIVE };
enum { STAY = HOST_LIFECYCLE_STAY, HOLD = HOST_LIFECYCLE_HOLD, WAKE = HOST_LIFECYCLE_WAKE };
struct step { unsigned long long at; int event, scene, parked, app_active, want, held, suspect, layer; };
static const struct sequence { const char *name; struct step steps[9]; } sequences[] = {
    {"both notifications", {{1000, BACK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}, {1500, RECHECK, BG, 0, 0, STAY, 1, 0, NO_LAYER},
        {9000, FORE, BG, 0, 0, WAKE, 0, 0, NO_LAYER}, {9010, RECHECK, BG, 0, 0, STAY, 0, 0, NO_LAYER}, {9100, RECHECK, ACTIVE, 0, 1, STAY, 0, 0, NO_LAYER},
        {9600, RECHECK, ACTIVE, 0, 1, STAY, 0, 0, NO_LAYER}}},
    {"the foreground names another scene", {{1000, BACK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}, {9000, RECHECK, INACTIVE, 0, 0, WAKE, 0, 0, NO_LAYER},
        {9100, RECHECK, ACTIVE, 0, 1, STAY, 0, 0, NO_LAYER}}},
    {"no foreground notification", {{1000, BACK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}, {8500, RECHECK, BG, 0, 0, STAY, 1, 0, NO_LAYER},
        {9000, RECHECK, ACTIVE, 0, 1, WAKE, 0, 0, NO_LAYER}}},
    {"no scene at the foreground, a new one later", {{1000, BACK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}, {9000, RECHECK, NONE, 0, 1, STAY, 1, 0, NO_LAYER},
        {9500, RECHECK, NONE, 0, 1, STAY, 1, 0, NO_LAYER}, {10000, RECHECK, ACTIVE, 0, 1, WAKE, 0, 0, NO_LAYER}}},
    {"no scene yet", {{1000, RECHECK, NONE, 0, 0, STAY, 0, 0, NO_LAYER}, {1100, RECHECK, NONE, 0, 1, STAY, 0, 0, NO_LAYER},
        {1200, RECHECK, INACTIVE, 0, 0, STAY, 0, 0, NO_LAYER}}},
    {"another scene is active, the game's is not", {{1000, BACK, BG, 0, 1, HOLD, 1, 0, NO_LAYER}, {1500, RECHECK, BG, 0, 1, STAY, 1, 0, NO_LAYER},
        {3400, RECHECK, BG, 0, 1, STAY, 1, 0, NO_LAYER}, {3500, RECHECK, BG, 0, 1, STAY, 1, 1, NO_LAYER}, {4000, RECHECK, BG, 0, 0, STAY, 1, 0, NO_LAYER},
        {4500, RECHECK, BG, 0, 1, STAY, 1, 0, NO_LAYER}, {6500, RECHECK, NONE, 0, 1, STAY, 1, 1, NO_LAYER}, {7000, BACK, BG, 0, 1, HOLD, 1, 0, NO_LAYER}}},
    {"another scene goes to the background", {{1000, RECHECK, ACTIVE, 0, 1, STAY, 0, 0, NO_LAYER}, {1500, RECHECK, INACTIVE, 0, 0, STAY, 0, 0, NO_LAYER}}},
    {"a background no notification told of", {{1000, RECHECK, ACTIVE, 0, 1, STAY, 0, 0, NO_LAYER}, {2000, RECHECK, BG, 0, 0, HOLD, 1, 0, NO_LAYER},
        {2010, RECHECK, INACTIVE, 0, 0, WAKE, 0, 0, NO_LAYER}}},
    {"quick there, back and there again", {{1000, BACK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}, {1050, FORE, BG, 0, 0, WAKE, 0, 0, NO_LAYER},
        {1100, BACK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}, {1150, RECHECK, BG, 0, 0, STAY, 1, 0, NO_LAYER}, {1650, RECHECK, BG, 0, 0, STAY, 1, 0, NO_LAYER},
        {2000, FORE, BG, 0, 0, WAKE, 0, 0, NO_LAYER}, {2600, RECHECK, ACTIVE, 0, 1, STAY, 0, 0, NO_LAYER}}},
    {"quick, the second background unannounced", {{1000, BACK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}, {1050, FORE, BG, 0, 0, WAKE, 0, 0, NO_LAYER},
        {1100, RECHECK, BG, 0, 0, STAY, 0, 0, NO_LAYER}, {1600, RECHECK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}}},
    {"a state that lags the background notification", {{1000, BACK, INACTIVE, 0, 0, HOLD, 1, 0, NO_LAYER},
        {1010, RECHECK, INACTIVE, 0, 0, STAY, 1, 0, NO_LAYER}, {1500, RECHECK, BG, 0, 0, STAY, 1, 0, NO_LAYER}}},
    {"the window put away for VR", {{1000, BACK, ACTIVE, 1, 1, STAY, 0, 0, NO_LAYER}, {1500, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, NO_LAYER},
        {2000, RECHECK, BG, 1, 0, STAY, 0, 0, NO_LAYER}, {3000, FORE, NONE, 0, 1, STAY, 0, 0, NO_LAYER}, {3600, RECHECK, ACTIVE, 0, 1, STAY, 0, 0, NO_LAYER}}},
    {"put away while held", {{1000, BACK, BG, 0, 0, HOLD, 1, 0, NO_LAYER}, {2000, RECHECK, BG, 1, 0, STAY, 1, 0, NO_LAYER},
        {2500, RECHECK, NONE, 1, 1, STAY, 1, 0, NO_LAYER}, {3000, RECHECK, ACTIVE, 1, 1, WAKE, 0, 0, NO_LAYER}}},
    /* the headset off in VR: every scene stays active, or none is; the layer decides, and its hold is no freeze */
    {"the headset off and on", {{1000, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED}, {1400, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED},
        {1500, RECHECK, ACTIVE, 1, 1, HOLD, 1, 0, PAUSED}, {3000, RECHECK, ACTIVE, 1, 1, STAY, 1, 0, PAUSED},
        {9000, FORE, ACTIVE, 1, 1, STAY, 1, 0, PAUSED}, {9100, RECHECK, ACTIVE, 1, 1, STAY, 1, 0, PAUSED},
        {9200, RECHECK, BG, 1, 0, WAKE, 0, 0, LIVE}, {9300, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, LIVE}}},
    {"a pause that doesn't last", {{1000, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED}, {1300, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, LIVE},
        {1600, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED}, {2000, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED}}},
    {"two short pauses far apart", {{1000, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED}, {1300, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED},
        {60000, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED}, {60300, RECHECK, ACTIVE, 1, 1, STAY, 0, 0, PAUSED},
        {60600, RECHECK, ACTIVE, 1, 1, HOLD, 1, 0, PAUSED}}},
    {"the headset off, then VR closes", {{1000, RECHECK, BG, 1, 0, STAY, 0, 0, PAUSED}, {1400, RECHECK, BG, 1, 0, STAY, 0, 0, PAUSED},
        {1600, RECHECK, BG, 1, 0, HOLD, 1, 0, PAUSED},
        {5000, RECHECK, BG, 1, 0, WAKE, 0, 0, LIVE}}},
};
static void decisions(void)
{
    for (unsigned i = 0; i < sizeof(sequences) / sizeof(sequences[0]); i++) {
        struct host_lifecycle_state state = {0};
        for (const struct step *step = sequences[i].steps; step < sequences[i].steps + 9 && step->at; step++) {
            struct host_lifecycle_view view = {(enum host_lifecycle_scene)step->scene, step->parked, step->app_active, step->at,
                (enum host_lifecycle_layer)step->layer};
            int got = (int)host_lifecycle_decide(&state, (enum host_lifecycle_event)step->event, &view);
            int suspect = host_lifecycle_hold_suspect(&state, step->at);
            if (got == step->want && state.held == step->held && suspect == step->suspect) continue;
            fprintf(stderr, "%s, at %llu: step %d held %d suspect %d, wanted %d %d %d\n", sequences[i].name, step->at,
                got, state.held, suspect, step->want, step->held, step->suspect);
            exit(1);
        }
    }
    /* From any state: the game's scene staying in the foreground ends a hold, and staying in the background starts
       one, within one settling time, whatever came before; an unknown state changes nothing. */
    for (int first = RECHECK; first <= FORE; first++)
        for (int second = RECHECK; second <= FORE; second++)
            for (int before = NONE; before <= ACTIVE; before++)
                for (int after = NONE; after <= ACTIVE; after++) {
                    struct host_lifecycle_state state = {0};
                    struct host_lifecycle_view view = {(enum host_lifecycle_scene)before, 0, 0, 1000, HOST_LIFECYCLE_LAYER_NONE};
                    host_lifecycle_decide(&state, (enum host_lifecycle_event)first, &view);
                    view.now += 20;
                    host_lifecycle_decide(&state, (enum host_lifecycle_event)second, &view);
                    int held = state.held;
                    view.scene = (enum host_lifecycle_scene)after;
                    view.now += HOST_LIFECYCLE_SETTLE_MS;
                    host_lifecycle_decide(&state, HOST_LIFECYCLE_RECHECK, &view);
                    assert(state.held == (after == NONE ? held : after == BG));
                }
}

int main(void)
{
    alarm(TEST_WAIT_WATCHDOG_SECONDS);
    decisions();
    /* Clear before entry must return immediately, including off main. */
    host_lifecycle_hold(NULL);
    assert(!spins && !atomic_load(&waits));
    for (int flag = 0; flag <= 1; flag++) {
        threaded = flag;
        on_main = 1;
        atomic_store(&backgrounded, 1);
        host_lifecycle_hold(NULL);
        assert(!atomic_load(&backgrounded));
    }
    assert(spins == 2 && !atomic_load(&waits));
    /* Flag off preserves the original calling-thread run-loop path. */
    threaded = 0; on_main = 0;
    atomic_store(&backgrounded, 1);
    host_lifecycle_hold(NULL);
    assert(spins == 3 && !atomic_load(&waits));
    threaded = 1;

    /* Multiple waiters, spurious broadcasts, and repeated background cycles. */
    for (unsigned cycle = 0; cycle < 100; cycle++) {
        pthread_t workers[2];
        atomic_store(&returned, 0);
        host_lifecycle_wait_set(&foreground_wait, &backgrounded, 1);
        unsigned began = atomic_load(&waits);
        for (unsigned i = 0; i < 2; i++) assert(!pthread_create(&workers[i], NULL, hold, NULL));
        wait_for(began + 2);
        pthread_mutex_lock(&foreground_wait.mutex);
        unsigned before = atomic_load(&waits);
        pthread_cond_broadcast(&foreground_wait.condition);
        pthread_mutex_unlock(&foreground_wait.mutex);
        wait_for(before + 2);
        assert(!atomic_load(&returned));
        host_lifecycle_wait_set(&foreground_wait, &backgrounded, 0);
        for (unsigned i = 0; i < 2; i++) assert(!pthread_join(workers[i], NULL));
        assert(atomic_load(&returned) == 2);
    }
    /* A missed signal still releases the worker at a timed recheck. */
    pthread_t worker;
    atomic_store(&returned, 0);
    host_lifecycle_wait_set(&foreground_wait, &backgrounded, 1);
    unsigned began = atomic_load(&waits);
    assert(!pthread_create(&worker, NULL, hold, NULL));
    wait_for(began + 2);
    atomic_store(&backgrounded, 0);
    assert(!pthread_join(worker, NULL));
    assert(atomic_load(&returned) == 1 && spins == 3);
    /* A foreground notification before the wait starts cannot be lost. */
    for (unsigned i = 0; i < 100; i++) {
        host_lifecycle_wait_set(&foreground_wait, &backgrounded, 1);
        assert(!pthread_create(&worker, NULL, hold, NULL));
        host_lifecycle_wait_set(&foreground_wait, &backgrounded, 0);
        assert(!pthread_join(worker, NULL));
    }
    /* The work before the wait runs once a hold that waits, in the background, and never for one that does not. */
    threaded = 1;
    host_lifecycle_hold(before_waiting);
    assert(!atomic_load(&befores));
    for (unsigned i = 0; i < 20; i++) {
        atomic_store(&returned, 0);
        host_lifecycle_wait_set(&foreground_wait, &backgrounded, 1);
        unsigned began = atomic_load(&waits);
        assert(!pthread_create(&worker, NULL, hold_with_drain, NULL));
        wait_for(began + 1);
        host_lifecycle_wait_set(&foreground_wait, &backgrounded, 0);
        assert(!pthread_join(worker, NULL));
    }
    assert(atomic_load(&befores) == 20 && atomic_load(&befores_in_background) == 20);
    /* The background arrives while the hold is blocked on the lock (after any check made before it): the work still
       comes before the wait, and the main thread's lock is never held across it. */
    for (unsigned i = 0; i < 20; i++) {
        unsigned before = atomic_load(&befores);
        pthread_mutex_lock(&foreground_wait.mutex);
        unsigned began = atomic_load(&waits);
        assert(!pthread_create(&worker, NULL, hold_with_drain, NULL));
        pause_briefly();
        atomic_store(&backgrounded, 1);
        pthread_mutex_unlock(&foreground_wait.mutex);
        wait_for(began + 1);
        assert(atomic_load(&befores) == before + 1);
        host_lifecycle_wait_set(&foreground_wait, &backgrounded, 0);
        assert(!pthread_join(worker, NULL));
    }
    /* before_waiting runs without the lock: the main thread's notification can take it meanwhile */
    assert(!atomic_load(&before_had_lock));
    assert(!pthread_mutex_trylock(&foreground_wait.mutex));
    pthread_mutex_unlock(&foreground_wait.mutex);
    puts("PASS: hold decisions, lifecycle routing, foreground wakes, spurious wakes, repeated holds, timed fallback, work before the wait");
    return 0;
}
