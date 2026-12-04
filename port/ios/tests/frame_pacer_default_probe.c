/* The frame pacer's default frames in flight as host_frame_pacer.c reads it (frame_pacer.h's
   frame_pacer_in_flight_default): two with the encode thread off, one with it on, and an explicit
   display.frames_in_flight over either; and the trace fields a frame carries for adaptive frames in flight (slot wait,
grant, present). Built by tools/ios_test.py with the shared host stubs. */
#include "frame_pacer.h"
#include "host_frame_pacer.h"
#include "../../linux/src/late_start_mode.h"
#include "ios_host.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "probe_config.h"

static int encode_thread, checks, failures;
static double rate_target;
static const char *frames_in_flight = "";
static const char *frame_source = "";
static const char *late_start = "";

#define CHECK(condition) do { checks++; if (!(condition)) { failures++; \
    fprintf(stderr, "frame_pacer_default_probe: line %d: %s\n", __LINE__, #condition); } } while (0)

int host_gpu_encode_thread_on(void) { return encode_thread; }
int host_frame_rate_unlimited(void) { return 0; }
double host_frame_rate_cap(void) { return 0.0; }
double host_frame_rate_target(void) { return rate_target; }
double host_config_real(const char *name, double fallback) { (void)name; return fallback; }
PROBE_CONFIG_STRINGS({"display.frames_in_flight", frames_in_flight}, {"display.frame_source", frame_source},
    {"display.late_start", late_start})
void platform_log(const char *format, ...);

static int started_in_flight(int thread, const char *setting)
{
    encode_thread = thread;
    frames_in_flight = setting;
    frame_pacer_start(0);
    frame_pacer_stop();
    return frame_pacer_in_flight();
}

int main(void)
{
    CHECK(started_in_flight(0, "") == 2);
    CHECK(started_in_flight(1, "") == 1);
    CHECK(started_in_flight(1, "2") == 2);
    CHECK(started_in_flight(0, "1") == 1);
    CHECK(started_in_flight(1, "system") == 0);
    /* (the system's pacer keeps a fixed limit: "auto" and the thread's default fall back to theirs, not one) */
    frame_source = "system";
    CHECK(started_in_flight(0, "auto") == 2);
    CHECK(started_in_flight(1, "") == 1);
    frame_source = "";
    /* one frame in flight: the second frame finds the slot taken and waits; both record their grant and present */
    {
        struct frame_pacer_frame first, second;

        encode_thread = 1;
        frames_in_flight = "1";
        frame_pacer_start(0);
        CHECK(frame_pacer_frame_begin(&first, 1, 0.0, 1) == 1);
        CHECK(first.slot && !first.slot_waited && !first.others_in_flight && first.granted > 0.0 && first.presenting == 0.0);
        frame_pacer_present(&first);
        CHECK(first.presenting >= first.granted);
        frame_pacer_frame_begin(&second, 2, 0.0, 1);
        CHECK(second.slot_waited && second.granted >= first.presenting);
        /* (it gave up waiting: the first frame still holds the one slot, so the second holds none) */
        CHECK(!second.slot && !second.others_in_flight);
        frame_pacer_presented(&first, 0.0);
        frame_pacer_frame_dropped(&second);
        frame_pacer_stop();
        /* two in flight: the second frame takes the second slot at once, with the first still in flight */
        frames_in_flight = "2";
        frame_pacer_start(0);
        frame_pacer_frame_begin(&first, 4, 0.0, 1);
        frame_pacer_frame_begin(&second, 5, 0.0, 1);
        CHECK(second.slot && !second.slot_waited && second.others_in_flight == 1);
        frame_pacer_presented(&first, 0.0);
        frame_pacer_presented(&second, 0.0);
        frame_pacer_stop();
        frames_in_flight = "";
        /* (a frame that does not wait for the display asks for no slot and records no grant) */
        frame_pacer_start(0);
        CHECK(frame_pacer_frame_begin(&first, 3, 0.0, 0) == 1 && !first.slot && first.granted == 0.0);
        frame_pacer_stop();
    }
    /* the encode thread switched on between frames (a map load's change of workload context): the rule starts again for the
       adaptive default, and the two frames presented just before still hold their slots, so a third waits for one */
    {
        struct frame_pacer_frame first, second, third;

        encode_thread = 0;
        frames_in_flight = "";
        frame_pacer_start(0);
        frame_pacer_frame_begin(&first, 7, 0.0, 1);
        frame_pacer_frame_begin(&second, 8, 0.0, 1);
        CHECK(first.slot && second.slot);
        encode_thread = 1;
        frame_pacer_encode_mode_changed();
        frame_pacer_frame_begin(&third, 9, 0.0, 1);
        CHECK(third.slot_waited && !third.slot);
        frame_pacer_presented(&first, 0.0);
        frame_pacer_presented(&second, 0.0);
        frame_pacer_frame_dropped(&third);
        frame_pacer_stop();
        /* (not started: nothing to change) */
        frame_pacer_encode_mode_changed();
    }
    /* adaptive (the thread's default, or "auto"): it starts at two, and a fitting stream of presented frames takes it
       to one; an explicit "1" is fixed at one from the start */
    {
        static const char *const adaptive[][2] = { { "1", "" }, { "0", "auto" } };

        for (int c = 0; c < 2; c++)
        {
            struct frame_pacer_frame frame[2];
            double at = 1000.0;

            encode_thread = adaptive[c][0][0] == '1';
            frames_in_flight = adaptive[c][1];
            frame_pacer_start(0);
            frame_pacer_refresh(at, 1.0 / 60.0);
            frame_pacer_gpu_time(0.004);
            frame_pacer_frame_begin(&frame[0], 1, 0.0, 1);
            frame_pacer_frame_begin(&frame[1], 2, 0.0, 1);
            CHECK(frame[0].slot && frame[1].slot && frame[1].others_in_flight == 1);
            frame_pacer_presented(&frame[0], at);
            frame_pacer_presented(&frame[1], at += 1.0 / 60.0);
            for (unsigned long number = 3; number < 3 + 120; number++)
            {
                frame_pacer_frame_begin(&frame[0], number, 0.0, 1);
                frame_pacer_present(&frame[0]);
                frame_pacer_presented(&frame[0], at += 1.0 / 60.0);
            }
            /* (now at one: a frame that holds the slot makes the next one wait) */
            frame_pacer_frame_begin(&frame[0], 200, 0.0, 1);
            frame_pacer_frame_begin(&frame[1], 201, 0.0, 1);
            CHECK(frame[0].slot && frame[1].slot_waited && !frame[1].slot);
            /* (the wait it logs runs from the wait's start to the grant) */
            CHECK(frame[1].wait_began > 0.0 && frame[1].granted >= frame[1].wait_began && frame[0].wait_began == 0.0);
            frame_pacer_presented(&frame[0], at += 1.0 / 60.0);
            frame_pacer_stop();
        }
        /* explicit one: fixed from the first frame */
        encode_thread = 1;
        frames_in_flight = "1";
        frame_pacer_start(0);
        {
            struct frame_pacer_frame frame[2];

            frame_pacer_frame_begin(&frame[0], 1, 0.0, 1);
            frame_pacer_frame_begin(&frame[1], 2, 0.0, 1);
            CHECK(frame[0].slot && frame[1].slot_waited && !frame[1].slot);
            frame_pacer_presented(&frame[0], 0.0);
        }
        frame_pacer_stop();
        frames_in_flight = "";
    }
    /* the game calls frame_pacer_frame_start every frame, which sets the limit again from the rule and
    display.frames_in_flight_at_30: a stream whose GPU time does not fit a refresh must still get its second slot, and
    the at-30 cap pins one only while the frame rate in force is 30 or lower (main's cap once overwrote the rule's two) */
    {
        static const struct { double target; int at_30; int second_slot; } cases[] = {
            { 0.0, 0, 1 }, { 60.0, 0, 1 }, { 60.0, 1, 1 }, { 30.0, 0, 1 }, { 30.0, 2, 1 }, { 30.0, 1, 0 }, { 29.97, 1, 0 },
        };

        for (size_t index = 0; index < sizeof(cases) / sizeof(cases[0]); index++)
        {
            struct frame_pacer_frame frame[2];

            encode_thread = 1;
            frames_in_flight = "";
            rate_target = cases[index].target;
            frame_pacer_start(0);
            frame_pacer_in_flight_at_30_set(cases[index].at_30);
            frame_pacer_refresh(1000.0, 1.0 / 60.0);
            frame_pacer_gpu_time(0.020);
            frame_pacer_frame_start(0);
            frame_pacer_frame_begin(&frame[0], 1, 0.0, 1);
            frame_pacer_frame_start(0);
            frame_pacer_frame_begin(&frame[1], 2, 0.0, 1);
            CHECK(frame[0].slot);
            CHECK(!!frame[1].slot == cases[index].second_slot);
            frame_pacer_presented(&frame[0], 1000.0);
            if (frame[1].slot)
                frame_pacer_presented(&frame[1], 1000.02);
            frame_pacer_stop();
        }
        rate_target = 0.0;
    }
    /* a pin by display.frames_in_flight_at_30 and its end: what the rule saw before the pin is not judged against the
    frames after it, so a stream that needs two gets its second slot again at 60 (the first re-check's case A) */
    {
        struct frame_pacer_frame frame[2];
        double at = 1000.0;
        long number = 1;

        encode_thread = 1;
        frames_in_flight = "";
        rate_target = 60.0;
        frame_pacer_start(0);
        frame_pacer_in_flight_at_30_set(1);
        frame_pacer_refresh(at, 1.0 / 60.0);
        frame_pacer_gpu_time(0.020);
        for (int phase = 0; phase < 3; phase++)
        {
            double step = phase == 1 ? 1.0 / 30.0 : 1.0 / 60.0;
            int frames = phase == 1 ? 300 : 180;

            rate_target = phase == 1 ? 30.0 : 60.0;
            for (int count = 0; count < frames; count++)
            {
                frame_pacer_frame_start(0);
                frame_pacer_frame_begin(&frame[0], number++, 0.0, 1);
                at += step;
                frame_pacer_presented(&frame[0], at);
            }
        }
        frame_pacer_frame_start(0);
        frame_pacer_frame_begin(&frame[0], number++, 0.0, 1);
        frame_pacer_frame_start(0);
        frame_pacer_frame_begin(&frame[1], number++, 0.0, 1);
        CHECK(frame[0].slot && frame[1].slot);
        frame_pacer_stop();
        rate_target = 0.0;
    }
    /* display.late_start in force: the host's own read of the setting until the game hands over the value for the
    workload context and scene class (host_late_start_scene), which a restart keeps; the numbers the game passes are
    frame_pacer_late_start_mode's (late_start_mode.h, which the game includes too) */
    {
        int rate = -1;

        CHECK(frame_pacer_late_start_mode("") == 0 && frame_pacer_late_start_mode("false") == 1 &&
            frame_pacer_late_start_mode("true") == 2 && frame_pacer_late_start_mode("extended") == 3 &&
            frame_pacer_late_start_mode("extended_all") == 4);
        encode_thread = 0;
        frames_in_flight = "";
        /* (this probe is not a Mac app build: empty is off, as on an iPhone, iPad or Apple TV) */
        frame_pacer_start(0);
        CHECK(!strcmp(frame_pacer_late_start_in_force(&rate), "false") && rate == 0);
        frame_pacer_stop();
        late_start = "true";
        frame_pacer_start(0);
        CHECK(!strcmp(frame_pacer_late_start_in_force(&rate), "true") && rate == 0);
        frame_pacer_stop();
        late_start = "extended";
        frame_pacer_start(0);
        CHECK(!strcmp(frame_pacer_late_start_in_force(&rate), "extended") && rate == 60);
        /* the game's value for the workload now, while frames run */
        host_late_start_scene(FRAME_PACER_LATE_START_EXTENDED, 30);
        CHECK(!strcmp(frame_pacer_late_start_in_force(&rate), "extended") && rate == 30);
        host_late_start_scene(FRAME_PACER_LATE_START_FALSE, 30);
        CHECK(!strcmp(frame_pacer_late_start_in_force(&rate), "false") && rate == 0);
        host_late_start_scene(FRAME_PACER_LATE_START_EXTENDED_ALL, 60);
        CHECK(!strcmp(frame_pacer_late_start_in_force(&rate), "extended_all") && rate == 0);
        host_late_start_scene(FRAME_PACER_LATE_START_EXTENDED, 30);
        frame_pacer_stop();
        /* a restart keeps what the game said last, whatever the base configuration says */
        late_start = "";
        frame_pacer_start(0);
        CHECK(!strcmp(frame_pacer_late_start_in_force(&rate), "extended") && rate == 30);
        /* the report's name once the extended rules have stopped late starts for good at the share of the display in
        force (at that share alone, and a change of mode keeps the stop): not "extended", whose late start those
        frames do not have */
        {
            struct frame_pacer_extended_set set;

            memset(&set, 0, sizeof(set));
            frame_pacer_extended_of(&set, frame_pacer_extended_share(2.0))->off = 1;
            CHECK(frame_pacer_extended_set_stopped(&set, 2.0) && !frame_pacer_extended_set_stopped(&set, 1.0));
            frame_pacer_extended_set_reset(&set);
            CHECK(frame_pacer_extended_set_stopped(&set, 2.0) && !frame_pacer_extended_set_stopped(&set, 4.0));
            CHECK(!strcmp(frame_pacer_late_start_name(0, 1, 30, frame_pacer_extended_set_stopped(&set, 2.0)), "extended_stopped"));
            CHECK(!strcmp(frame_pacer_late_start_name(0, 1, 0, 1), "extended_stopped"));
            CHECK(!strcmp(frame_pacer_late_start_name(0, 1, 30, frame_pacer_extended_set_stopped(&set, 1.0)), "extended"));
            CHECK(!strcmp(frame_pacer_late_start_name(0, 1, 0, 0), "extended_all"));
            /* (the stop is the extended rules' alone) */
            CHECK(!strcmp(frame_pacer_late_start_name(1, 0, 0, 1), "true") && !strcmp(frame_pacer_late_start_name(0, 0, 0, 1), "false"));
        }
        /* a change of mode with frames in flight: their shown notices are not the new rules' (the extended rules'
        aims would reach the rules before them), and nothing stops the frames after */
        {
            struct frame_pacer_frame frame[2];
            unsigned long number = 9000;
            double at = 0.0;

            rate_target = 30.0;
            frame_pacer_frame_start(0);
            frame_pacer_frame_begin(&frame[0], number++, 0.0, 1);
            frame_pacer_frame_start(0);
            frame_pacer_frame_begin(&frame[1], number++, 0.0, 1);
            host_late_start_scene(FRAME_PACER_LATE_START_CLASSIC, 0);
            CHECK(!strcmp(frame_pacer_late_start_in_force(&rate), "true"));
            at += 1.0 / 30.0;
            frame_pacer_presented(&frame[0], at);
            at += 1.0 / 30.0;
            frame_pacer_presented(&frame[1], at);
            frame_pacer_frame_start(0);
            CHECK(frame_pacer_frame_begin(&frame[0], number++, 0.0, 1) == 1 && frame[0].slot);
            frame_pacer_presented(&frame[0], at + 1.0 / 30.0);
            rate_target = 0.0;
        }
        frame_pacer_stop();
    }
    if (failures)
        return 1;
    printf("frame_pacer_default_probe: %d checks passed\n", checks);
    return 0;
}
