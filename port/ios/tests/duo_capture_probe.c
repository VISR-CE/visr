/* The camera that keeps the Duo's cover scene, over generated lives of the app: the home screen, calls and other camera
   apps, the fold, players joining and leaving, permission, failed starts and broken sessions. The system's side is
   modeled as it behaves: a started session that is interrupted does not run, and runs again by itself when the
   interruption ends. Once the capture queue has caught up, the camera is on only while it is wanted, and is on when it
   is wanted and can be. */
#include "host_duo_dual_policy.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

enum event { ACT, BEGAN, ENDED, BROKE };
static struct host_duo_capture state;
static enum event queue[4096];
static unsigned session_of[4096], first, last;
static int exists, started;          /* started: startRunning without a stopRunning since */
static unsigned session;             /* counts sessions: an event of an old one is dropped */
static int blocked, fails, wanted, change_during_start;
static double now;
static unsigned starts, spent;       /* spent: starts since the last interruption, broken session or unwanted step */

static int running(void) { return exists && started && !blocked; }
static void post(enum event event) { assert(last < 4096); queue[last] = event; session_of[last++] = session; }
static void give_up(void) { exists = started = 0; ++session; }

static void act(void)
{
    for (;;) {
        enum host_duo_capture_action action = host_duo_capture_step(&state, wanted, exists, running(), now);
        if (!wanted) spent = 0;
        if (action == HOST_DUO_CAPTURE_NOTHING) return;
        if (action == HOST_DUO_CAPTURE_GIVE_UP) { give_up(); continue; }
        ++starts;
        assert(++spent <= HOST_DUO_CAPTURE_ATTEMPTS);
        if (fails) continue;          /* configure failed */
        exists = started = 1;
        if (blocked) post(BEGAN);
        if (change_during_start) { change_during_start = 0; wanted = !wanted; post(ACT); }
    }
}

static void deliver(void)
{
    enum event event = queue[first];
    unsigned of = session_of[first++];
    if (event != ACT && (of != session || !exists)) return;
    switch (event) {
    case ACT: break;
    case BEGAN: case ENDED: host_duo_capture_interruption(&state, event == ENDED); spent = 0; break;
    case BROKE: host_duo_capture_failed(&state, now); give_up(); break;
    }
    act();
}

static void block(int next)
{
    if (next == blocked) return;
    blocked = next;
    if (exists && started) post(next ? BEGAN : ENDED);
}

static struct host_duo_dual_input input(void)
{
    static struct host_duo_dual_input in = {HOST_DUO_AUTO, 1, 1, HOST_POSTURE_LAPTOP_L, 1, 2,
        HOST_DUO_PERMISSION_GRANTED, HOST_DUO_YES, 0, 0};
    switch (rand() % 10) {
    case 0: in.app_active = !in.app_active; block(!in.app_active); break;   /* the home screen takes the camera */
    case 1: case 2: in.posture = (enum host_posture)(rand() % 2 ? HOST_POSTURE_LAPTOP_L : rand() % 5); break;
    case 3: in.local_players = rand() % 3 ? 2 : (unsigned)(rand() % 5); break;
    case 4: in.permission = rand() % 4 ? HOST_DUO_PERMISSION_GRANTED : HOST_DUO_PERMISSION_REFUSED; break;
    case 5: if (in.app_active) block(rand() % 2); break;                   /* a call, another camera app */
    case 6: in.strained = rand() % 4 == 0; break;
    case 8: in.other_output = rand() % 4 == 0; break;
    case 7: in.cover_upright = rand() % 4 != 0; break;
    default: break;
    }
    return in;
}

int main(void)
{
    unsigned on = 0, waits = 0;
    srand(3);
    for (unsigned round = 0; round < 60000; round++) {
        first = last = 0;
        for (int steps = 1 + rand() % 12; steps; steps--) {
            int next = host_duo_dual_decide(input()).want_camera_session;
            fails = rand() % 12 == 0;
            change_during_start = rand() % 20 == 0;
            now += rand() % 100 / 100.0;
            int was = wanted;
            wanted = next;
            if (next || was || exists) post(ACT);             /* setSessionWanted: */
            if (exists && started && rand() % 30 == 0) post(BROKE);
            while (first < last && rand() % 3) deliver();     /* (the queue falls behind) */
        }
        change_during_start = 0;
        while (first < last) deliver();
        assert(wanted || (!exists && !started));              /* nothing left for the system to resume */
        int was_blocked = blocked;
        blocked = 0;                                          /* ...so a camera freed later stays off */
        assert(wanted || !running());
        blocked = was_blocked;
        /* wanted, and the camera can be had: the polls bring it on, or the attempts are spent */
        fails = 0;
        for (int polls = 0; wanted && polls < 20; polls++) {
            now += 0.5;
            post(ACT);
            while (first < last) deliver();
        }
        if (wanted && !blocked) {
            assert(running() || state.attempts >= HOST_DUO_CAPTURE_ATTEMPTS);
            on += (unsigned)running();
            waits += !running();
        }
    }
    assert(on > 1000 && starts > 1000 && waits < on / 10);
    printf("duo capture: passed (%u on, %u starts, %u spent)\n", on, starts, waits);
    return 0;
}
