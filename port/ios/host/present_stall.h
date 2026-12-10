#pragma once
#include <stdint.h>

/* When a frame-present stall gets reported (host_present_stall.c). A stall is a stretch of at least
limit nanoseconds with no present, counted only while the app is in the foreground and drawing on
screen: time in the background or in an offscreen benchmark restarts the count. Nothing is reported
before the first present (startup and the first map load have their own logs), and each stall is
reported once; a present after the report ends it. */
struct present_stall {
    uint64_t quiet_since;   /* when the last background or offscreen stretch ended */
    uint64_t reported_for;  /* the last present the current report was about; 0 when none */
    int reported;
};

/* now and last_present are monotonic nanoseconds (0 = never presented); quiet is nonzero while the
app is backgrounded or rendering offscreen. Returns how long the stall has lasted when it should be
reported now, else 0. */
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
