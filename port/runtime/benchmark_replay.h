/* How closely a replay followed its take: the build the take was recorded on, and the ticks whose global random
   seed was not the recording's. A replay can stay within the route's distance tolerance and still fight another
   fight, so distance alone does not show it. Header-only so the guest and the portable probes share it. */
#ifndef HALO_BENCHMARK_REPLAY_H
#define HALO_BENCHMARK_REPLAY_H
#include <stdio.h>
#include <string.h>

#define BENCHMARK_REPLAY_JSON_SIZE 320
/* the worst distance of a run that compared no route point (a take without a .checks file) */
#define BENCHMARK_REPLAY_NO_ROUTE (-1.0)

struct benchmark_replay {
    /* the .route's "version"; empty when the take does not name one (the first recordings have no such line) */
    char recorded_build[32];
    /* ticks that had a recorded seed to compare, and those where the game's was another */
    long seed_checks, seed_misses;
    long first_miss_segment, first_miss_tick;
};

/* one line of a .route; every other key, and a build name with anything but a version's characters, is ignored */
static inline void benchmark_replay_route_line(struct benchmark_replay *replay, const char *line) {
    static const char allowed[] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._+-";
    char build[sizeof(replay->recorded_build)];
    if (sscanf(line, "version = %31s", build) == 1 && build[strspn(build, allowed)] == 0 && strcmp(build, "unknown"))
        memcpy(replay->recorded_build, build, strlen(build) + 1);
}

/* 1 at the first tick that misses: the tick before it drew a different count of random numbers */
static inline int benchmark_replay_seed(struct benchmark_replay *replay, long segment, long tick,
    unsigned long found, unsigned long recorded) {
    replay->seed_checks++;
    if (found == recorded) return 0;
    if (replay->seed_misses++) return 0;
    replay->first_miss_segment = segment;
    replay->first_miss_tick = tick;
    return 1;
}

static inline const char *benchmark_replay_build(const struct benchmark_replay *replay) {
    return replay->recorded_build[0] ? replay->recorded_build : "unknown";
}

/* one line for logs and the text report */
static inline void benchmark_replay_text(const struct benchmark_replay *replay, char *text, size_t size) {
    if (!replay->seed_checks)
        snprintf(text, size, "recorded on build %s; the take has no random seeds to check", benchmark_replay_build(replay));
    else if (!replay->seed_misses)
        snprintf(text, size, "recorded on build %s; all %ld random seeds matched", benchmark_replay_build(replay),
            replay->seed_checks);
    else
        snprintf(text, size, "recorded on build %s; LEFT THE TAKE'S PATH: %ld of %ld random seeds differed, first at "
            "segment %ld, tick %ld", benchmark_replay_build(replay), replay->seed_misses, replay->seed_checks,
            replay->first_miss_segment, replay->first_miss_tick);
}

/* the "replay" object of a suite run; distances are in world units, and null when no route was compared */
static inline int benchmark_replay_json(const struct benchmark_replay *replay, double worst_distance, int drifted,
    char *json, size_t size) {
    char build[40] = "null", first[64] = "null", worst[32] = "null";
    int length;
    if (replay->recorded_build[0]) snprintf(build, sizeof(build), "\"%s\"", replay->recorded_build);
    if (replay->seed_misses)
        snprintf(first, sizeof(first), "{\"segment\":%ld,\"tick\":%ld}", replay->first_miss_segment, replay->first_miss_tick);
    if (worst_distance >= 0.0) snprintf(worst, sizeof(worst), "%.2f", worst_distance);
    length = snprintf(json, size, "{\"recorded_build\":%s,\"seed_checks\":%ld,\"seed_misses\":%ld,"
        "\"first_seed_miss\":%s,\"worst_route_distance\":%s,\"left_route\":%s}", build, replay->seed_checks,
        replay->seed_misses, first, worst, worst_distance < 0.0 ? "null" : drifted ? "true" : "false");
    return length > 0 && (size_t)length < size;
}
#endif
