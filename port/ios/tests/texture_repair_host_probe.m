/* The texture repair's host side without a game: its records and finished maps follow a delete of the cache folder. */
#include "test_wait.h"
#import "host_texture_repair.m"
#include <assert.h>
#include <sched.h>
#include <sys/stat.h>
#include "test_tmpdir.h"

static char cache_root[512];
static int walks;
/* a measured run (host_texture_measured_run in host_texture_upscale.m, which the upscaler's driver probe covers) */
static const char *measured;
const char *host_texture_measured_run(void) { return measured; }
int host_device_profile_peek(const char *root, const char *name, char *text, size_t size) { (void)root; (void)name; (void)text; (void)size; return 0; }
void host_texture_cache_path(const char *root, char *text, size_t size) { (void)root; snprintf(text, size, "%s", cache_root); }
/* one map; walking it does what on_walk says, and finishes it when that is nothing */
int host_texture_source_scan(const char *root, host_texture_map_callback callback, void *context) {
    char path[600];
    snprintf(path, sizeof(path), "%s/maps/a10.map", root);
    return callback(context, path);
}
static int (^on_walk)(const char *path, host_texture_source_callback callback, void *context);
int host_texture_source_walk_map(const char *path, host_texture_source_callback callback, void *context) {
    walks++;
    /* held for the call: a walk may name the next one */
    __attribute__((objc_precise_lifetime)) int (^walk)(const char *, host_texture_source_callback, void *) = on_walk;
    return walk ? walk(path, callback, context) : 1;
}
static int encoded;
enum texture_upscale_encode_result texture_upscale_encode_raw(const struct texture_upscale_rgba_level *levels, unsigned count,
    uint32_t width, uint32_t height, uint64_t hash, uint64_t recipe, void **bytes, size_t *size) {
    (void)levels; (void)count; (void)width; (void)height; (void)hash; (void)recipe;
    encoded++;
    *bytes = calloc(1, *size = 16);
    return TEXTURE_UPSCALE_ENCODE_OK;
}
/* a format the repair leaves alone: the callback answers only whether the walk may go on */
static int may_go_on(host_texture_source_callback callback, void *context) {
    struct host_texture_source other = { .hash = 1, .width = 4, .height = 4, .format = 0, .level_count = 1 };
    return callback(context, &other);
}
/* a 5:6:5 lightmap with a slow ramp, which the repair rebuilds */
enum { RAMP_WIDTH = 128, RAMP_HEIGHT = 96 };
static uint8_t stored_step(double value, int bits) {
    int top = (1 << bits) - 1, step = (int)(value * top / 255 + 0.5);
    return (uint8_t)(step << (8 - bits) | step >> (2 * bits - 8));
}
static int ramp(host_texture_source_callback callback, void *context, uint64_t hash) {
    static uint8_t rgba[RAMP_WIDTH * RAMP_HEIGHT * 4];
    for (int y = 0; y < RAMP_HEIGHT; y++)
        for (int x = 0; x < RAMP_WIDTH; x++) {
            uint8_t *texel = rgba + (y * RAMP_WIDTH + x) * 4;
            double fall = 30 + 0.45 * x + 0.2 * y;
            texel[0] = stored_step(fall, 5); texel[1] = stored_step(fall * 0.9 + 3, 6); texel[2] = stored_step(fall * 0.6 + 10, 5);
            texel[3] = 255;
        }
    struct host_texture_source s = { .hash = hash, .width = RAMP_WIDTH, .height = RAMP_HEIGHT,
        .format = TEXTURE_REPAIR_FORMAT_R5G6B5, .level_count = 1, .rgba = rgba, .rgba_size = sizeof(rgba) };
    return callback(context, &s);
}
static int failures;
#define CHECK(condition, text) do { if (!(condition)) { failures++; fprintf(stderr, "FAIL: %s\n", text); } } while (0)
static void settle(void) { for (int i = 0; i < 4; i++) dispatch_sync(worker, ^{}); }

int main(void) { @autoreleasepool {
    char pattern[512], *root = test_mkdtemp(pattern, sizeof(pattern), "visr-repair-host"), maps[600];
    assert(root);
    snprintf(cache_root, sizeof(cache_root), "%s/cache", root);
    snprintf(maps, sizeof(maps), "%s/maps", root);
    assert(!mkdir(cache_root, 0700) && !mkdir(maps, 0700));
    strlcat(maps, "/a10.map", sizeof(maps));
    FILE *map = fopen(maps, "w"); assert(map); fputs("map", map); fclose(map);
    /* a record from an earlier launch, current recipe */
    struct texture_cache_record held = { .hash = 0x71, .width = 4, .height = 4, .recipe_key = REPAIR_RECIPE, .bytes = 16 };
    assert(!texture_cache_manifest_save_named(cache_root, MANIFEST_NAME, &held, 1));
    /* a measured run (bug class: background work running behind a benchmark's numbers): no walk at launch, none at a
       level's load, none at the menus; the records already made stay listed */
    measured = "benchmark suite";
    host_texture_repair_init(root);
    settle();
    host_texture_repair_map_will_load("a10");
    host_texture_repair_game_started(0);
    host_texture_repair_scan();
    settle();
    assert(walks == 0 && records.count == 1 && map_done.count == 0);
    /* not measured: the next scan does the work */
    measured = NULL;
    host_texture_repair_scan();
    settle();
    assert(walks == 1 && records.count == 1 && map_done.count == 1);
    /* Settings' delete (bug class: a delete that leaves another owner's in-memory copy of the folder's contents): the
       folder empties, the repair forgets what it held instead of saving it back, and walks the map again */
    assert(!texture_cache_delete_all(cache_root));
    host_texture_repair_cache_deleted();
    settle();
    assert(walks == 2 && records.count == 0 && map_done.count == 1);
    /* Bug class: a stop that a later request takes back. A delete stops the pass under way; a scan right after it (the
       app came back) must not let that pass go on. */
    NSString *a10 = @(maps);
    dispatch_semaphore_t entered = dispatch_semaphore_create(0), go = dispatch_semaphore_create(0);
    __block int went_on = -1;
    int before = walks;
    map_done = [NSMutableDictionary new];
    on_walk = ^(const char *path, host_texture_source_callback callback, void *context) {
        (void)path;
        on_walk = nil;
        dispatch_semaphore_signal(entered);
        dispatch_semaphore_wait(go, DISPATCH_TIME_FOREVER);
        went_on = may_go_on(callback, context);
        return went_on;
    };
    host_texture_repair_scan();
    assert(!dispatch_semaphore_wait(entered, TEST_WAIT_SEMAPHORE_TIMEOUT));
    host_texture_repair_cache_deleted();
    host_texture_repair_scan();
    host_texture_repair_game_started(0);
    dispatch_semaphore_signal(go);
    settle();
    CHECK(went_on == 0, "a stopped pass went on after a later scan");
    CHECK(walks == before + 2 && map_done.count == 1, "the pass after the stop did not do the map");
    /* A level's load waits for the pass in the way, and that wait counts in its budget. The pass in the way here ends
       only when the load has stopped it. */
    __block double stopped_at = 0, deadline = 0;
    map_done = [NSMutableDictionary new];
    on_walk = ^(const char *path, host_texture_source_callback callback, void *context) {
        (void)path;
        on_walk = ^(const char *again, host_texture_source_callback next, void *load) {
            (void)again; (void)next;
            deadline = ((struct walk *)load)->deadline;
            on_walk = nil;
            return 1;
        };
        dispatch_semaphore_signal(entered);
        while (may_go_on(callback, context)) sched_yield();
        stopped_at = now();
        return 0;
    };
    host_texture_repair_scan();
    assert(!dispatch_semaphore_wait(entered, TEST_WAIT_SEMAPHORE_TIMEOUT));
    host_texture_repair_map_will_load("a10");
    settle();
    CHECK(deadline > 0 && deadline <= stopped_at + LOAD_BUDGET_SECONDS, "the wait for the pass in the way was not counted");
    /* Bug class: a file replaced under its reader. The map changes while it is walked: the walk saw the old one. */
    map_done = [NSMutableDictionary new];
    on_walk = ^(const char *path, host_texture_source_callback callback, void *context) {
        (void)callback; (void)context;
        on_walk = nil;
        FILE *other = fopen(path, "w"); assert(other); fputs("another map", other); fclose(other);
        return 1;
    };
    before = walks;
    host_texture_repair_scan();
    settle();
    CHECK(map_level(a10) == MAP_PENDING, "a map replaced during its walk counted as done");
    host_texture_repair_scan();
    settle();
    CHECK(walks == before + 2 && map_level(a10) == MAP_COMPLETE, "the new map was not walked");
    /* Bug class: work that could not be stored counted as finished. Two textures, and a folder that refuses writes: the
       first failure ends the pass, and the map is still to do when there is room again. */
    map_done = [NSMutableDictionary new];
    on_walk = ^(const char *path, host_texture_source_callback callback, void *context) {
        (void)path;
        return ramp(callback, context, 0x81) && ramp(callback, context, 0x82) ? 1 : 0;
    };
    encoded = 0;
    assert(!chmod(cache_root, 0500));
    host_texture_repair_scan();
    settle();
    assert(!chmod(cache_root, 0700));
    CHECK(encoded == 1, "the pass went on to other textures after a failed write");
    CHECK(map_level(a10) == MAP_PENDING && records.count == 0, "a map whose records could not be written counted as done");
    host_texture_repair_scan();
    settle();
    CHECK(map_level(a10) == MAP_COMPLETE && records.count == 2, "the map was not done once there was room");
    /* A measured run that begins while a pass is under way stops it at its next texture, and a menu does not revive it. */
    map_done = [NSMutableDictionary new];
    on_walk = ^(const char *path, host_texture_source_callback callback, void *context) {
        (void)path;
        dispatch_semaphore_signal(entered);
        dispatch_semaphore_wait(go, DISPATCH_TIME_FOREVER);
        went_on = may_go_on(callback, context);
        return went_on;
    };
    host_texture_repair_scan();
    assert(!dispatch_semaphore_wait(entered, TEST_WAIT_SEMAPHORE_TIMEOUT));
    measured = "benchmark suite chosen at launch";
    host_texture_repair_measured_run_began();
    host_texture_repair_game_started(0);
    dispatch_semaphore_signal(go);
    settle();
    CHECK(went_on == 0 && map_done.count == 0, "a pass went on into a measured run");
    on_walk = nil;
    before = walks;
    /* a suite chosen after the work started (a tester build's launch screen; bug class: background work running behind
       a benchmark's numbers): from then on a load, the menus and a delete's fresh pass walk nothing */
    measured = "benchmark suite chosen at launch";
    host_texture_repair_measured_run_began();
    assert(!texture_cache_delete_all(cache_root));
    host_texture_repair_cache_deleted();
    host_texture_repair_map_will_load("a10");
    host_texture_repair_game_started(0);
    host_texture_repair_scan();
    settle();
    assert(walks == before && map_done.count == 0);
    struct texture_cache_record *loaded = NULL; size_t count = 9;
    assert(!texture_cache_manifest_load_named(cache_root, MANIFEST_NAME, &loaded, &count) && count == 0);
    free(loaded);
    [NSFileManager.defaultManager removeItemAtPath:@(root) error:nil];
    if (failures) return 1;
    puts("texture repair host: no work in a measured run, including one chosen after the start; records and finished maps follow a cache delete; a stop holds, and a changed map or a failed write stays to be done PASS");
} return 0; }
