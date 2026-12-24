#pragma once
#include <stdint.h>

/* When a frame-present stall gets reported (host_present_stall.c). The watchdog is armed only while
frames are presenting steadily: the guest says no map load or movie is under way (gameplay, menus and
pause all count; a map load ends it before the load starts), and at least PRESENT_STALL_ARM_PRESENTS
presents have come with no gap of limit or longer between them. A stall is then a stretch of at least
limit nanoseconds with no present; time disarmed (also in the background or in an offscreen
benchmark) restarts it. Each stall is reported once; a present after the report ends it. */
#define PRESENT_STALL_CHECK_NS (500ull * 1000 * 1000)
#define PRESENT_STALL_ARM_PRESENTS 30

struct present_stall {
    uint64_t quiet_since;   /* when the last disarmed stretch ended */
    uint64_t reported_for;  /* the last present the current report was about; 0 when none */
    int reported;
};

/* the run of regular presents after one at now, given the run count before it and the previous
present (0 = none): a gap of limit or longer starts a new run */
static inline uint32_t present_stall_count(uint64_t previous, uint64_t now, uint32_t count, uint64_t limit)
{
    if (!previous || now < previous || now - previous >= limit) return 1;
    return count < UINT32_MAX ? count + 1 : count;
}

/* whether a stall may be reported: no map load or movie is under way and presents have been regular */
static inline int present_stall_armed(int steady, uint32_t count)
{
    return steady && count >= PRESENT_STALL_ARM_PRESENTS;
}

/* whether time passes without presents for a good reason: disarmed, rendering offscreen, or in the background,
unless that hold goes on while the app is on screen (host_lifecycle_held_on_screen), which is a freeze */
static inline int present_stall_quiet(int armed, int in_background, int held_on_screen, int offscreen)
{
    return !armed || (in_background && !held_on_screen) || offscreen;
}

/* now and last_present are monotonic nanoseconds (0 = never presented); quiet is nonzero while the
watchdog is disarmed (present_stall_quiet). Returns how
long the stall has lasted when it should be reported now, else 0. */
static inline uint64_t present_stall_check(struct present_stall *s, uint64_t now, uint64_t last_present,
                                           int quiet, uint64_t limit)
{
    if (s->reported && last_present != s->reported_for) s->reported = 0;
    if (quiet) { s->quiet_since = now; return 0; }
    if (!last_present || !limit) return 0;
    uint64_t since = last_present > s->quiet_since ? last_present : s->quiet_since;
    if (s->reported || now < since || now - since < limit) return 0;
    s->reported = 1;
    s->reported_for = last_present;
    return now - since;
}
