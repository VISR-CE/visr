"""Run the host's preference and launch gate functions without an iCloud account."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def function(source, signature):
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


PREAMBLE = r'''
#import <Foundation/Foundation.h>
#include <stdatomic.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HOST_LOG_INFO 0
#define host_logf(...) ((void)0)
static _Atomic int cloud_active, cloud_delete_only, cloud_shows_status;
static dispatch_queue_t cloud_queue;
static dispatch_source_t cloud_timer;
int host_cloud_saves_enabled(void);
/* Use an isolated volatile preferences domain: no account or player preferences. */
@interface ProbeDefaults : NSObject
@property(class, readonly) ProbeDefaults *standardUserDefaults;
- (void)registerDefaults:(NSDictionary *)values;
- (BOOL)boolForKey:(NSString *)key;
- (id)objectForKey:(NSString *)key;
- (NSString *)stringForKey:(NSString *)key;
- (void)setBool:(BOOL)value forKey:(NSString *)key;
- (void)setObject:(id)value forKey:(NSString *)key;
@end
@implementation ProbeDefaults {
    NSMutableDictionary *stored;
    NSMutableDictionary *registered;
}
+ (ProbeDefaults *)standardUserDefaults {
    static ProbeDefaults *value;
    if (!value) { value = [ProbeDefaults new]; value->stored = [NSMutableDictionary new]; value->registered = [NSMutableDictionary new]; }
    return value;
}
- (void)registerDefaults:(NSDictionary *)values { [registered addEntriesFromDictionary:values]; }
- (BOOL)boolForKey:(NSString *)key { return [(stored[key] ?: registered[key]) boolValue]; }
- (id)objectForKey:(NSString *)key { return stored[key] ?: registered[key]; }
- (NSString *)stringForKey:(NSString *)key { return stored[key] ?: registered[key]; }
- (void)setBool:(BOOL)value forKey:(NSString *)key { stored[key] = @(value); }
- (void)setObject:(id)value forKey:(NSString *)key { stored[key] = value; }
@end
'''


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("xcrun"), reason="Foundation probe requires macOS")
def test_host_requires_opt_in_and_reenable_waits_for_launch(tmp_path):
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    functions = "\n".join(function(host, signature) for signature in [
        "static void cloud_publish(", "static void cloud_seen_on(", "static void cloud_clear_requests(",
        "static void cloud_take_requests(", "static void cloud_stop(", "int host_cloud_saves_enabled(",
        "int host_cloud_saves_sync_allowed(",
        "void host_cloud_saves_set_enabled(", "const char *host_cloud_saves_status(",
    ])
    # End at the first entitlement lookup. Reaching it represents cloud startup;
    # the rest of startup needs an account and is covered by the Apple builds.
    start = function(host, "void host_cloud_saves_start(")
    start = start[:start.index("    int in_profile =")] + "    startup_calls++;\n}"
    source = PREAMBLE + r'''
static int startup_calls;
'''
    source += (functions + "\n" + start).replace("NSUserDefaults", "ProbeDefaults")
    source += r'''
int main(void) { @autoreleasepool {
    assert(!host_cloud_saves_enabled());
    host_cloud_saves_start("unused", "unused");
    assert(!startup_calls && !host_cloud_saves_enabled());
    assert(!strcmp(host_cloud_saves_status(), "Off"));
    [ProbeDefaults.standardUserDefaults setBool:YES forKey:@"cloud_saves"];
    assert(!strcmp(host_cloud_saves_status(), "Starts next launch"));
    host_cloud_saves_set_enabled(1);
    assert(host_cloud_saves_enabled() && !atomic_load(&cloud_active));
    assert(!strcmp(host_cloud_saves_status(), "Starts next launch"));
    host_cloud_saves_start("unused", "unused");
    assert(startup_calls == (getenv("PROBE_SUPPRESS") ? 0 : 1));
    atomic_store(&cloud_active, 1);
    host_cloud_saves_set_enabled(0);
    assert(!host_cloud_saves_enabled() && !atomic_load(&cloud_active));
    cloud_publish(@"Up to date");
    assert(!strcmp(host_cloud_saves_status(), "Off"));
    host_cloud_saves_start("unused", "unused");
    assert(startup_calls == (getenv("PROBE_SUPPRESS") ? 0 : 1));
    host_cloud_saves_set_enabled(1);
    assert(!atomic_load(&cloud_active) && !host_cloud_saves_sync_allowed());
    atomic_store(&cloud_active, 1);
    [ProbeDefaults.standardUserDefaults setBool:NO forKey:@"cloud_saves"];
    assert(!host_cloud_saves_sync_allowed());
    [ProbeDefaults.standardUserDefaults setBool:YES forKey:@"cloud_saves"];
    assert(!host_cloud_saves_sync_allowed());
} return 0; }
'''
    path = tmp_path / "preferences.m"
    path.write_text(source)
    binary = tmp_path / "preferences"
    subprocess.run(["xcrun", "clang", "-fobjc-arc", "-fblocks", "-framework", "Foundation", str(path), "-o", str(binary)], check=True)
    # Even this environment value must not opt the player in.
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"HALO_RUNNER", "HALO_BENCHMARK_SUITE", "HALO_CLOUD_SAVES", "PROBE_SUPPRESS"}}
    for overrides in [{"HALO_CLOUD_SAVES": "1"},
                      {"HALO_CLOUD_SAVES": "0", "PROBE_SUPPRESS": "1"},
                      {"HALO_RUNNER": "1", "PROBE_SUPPRESS": "1"},
                      {"HALO_BENCHMARK_SUITE": "quick", "PROBE_SUPPRESS": "1"}]:
        subprocess.run([str(binary)], env={**environment, **overrides}, check=True)


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("xcrun"), reason="Foundation probe requires macOS")
def test_a_deletion_runs_once_with_saves_on_or_off_and_never_late(tmp_path):
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    functions = "\n".join(function(host, signature) for signature in [
        "static void cloud_publish(", "static void cloud_seen_on(", "static void cloud_clear_requests(",
        "static void cloud_take_requests(", "static void cloud_publish_delete_failure(", "static void cloud_stop(",
        "int host_cloud_saves_enabled(", "int host_cloud_saves_sync_allowed(", "void host_cloud_saves_set_enabled(",
        "const char *host_cloud_saves_status(", "void host_cloud_saves_start(",
        "void host_cloud_saves_directory_removed(",
    ])
    # the engine is replaced by counters; cloud_saves_probe.c covers the deletion itself
    source = PREAMBLE + r'''
#include "cloud_saves.h"
#undef HOST_LOG_WARN
#define HOST_LOG_WARN 1
#define HALO_CLOUD_CONTAINER "probe"
#define HALO_GUEST_SHA256 "probe"
#define HALO_PORT_GAME_STATE_SIZE 1
#define HALO_PORT_SAVED_GAME_VERSION 1
#define HALO_PORT_NETWORK_VERSION 1
#define HALO_NATIVE_MAC 1
static _Atomic int cloud_launch_done;
static char cloud_save_root[1024], cloud_state_path[1100];
static struct cloud_engine *cloud_engine;
static int in_container = 1, deletions, passes, restores, notes;
static enum cloud_status delete_result;
static void (^during_deletion)(void);
static int cloud_profile_has_container(NSString *name) { (void)name; return in_container; }
static int host_cloudkit_store(const char *name, struct cloud_store *store) { (void)name; memset(store, 0, sizeof(*store)); return 1; }
struct cloud_engine *cloud_engine_create(const struct cloud_config *config, const struct cloud_store *store)
{ (void)config; (void)store; return (struct cloud_engine *)&deletions; }
enum cloud_status cloud_engine_delete_cloud(struct cloud_engine *engine)
{ (void)engine; deletions++; if (during_deletion) during_deletion(); return delete_result; }
enum cloud_status cloud_engine_restore_copy(struct cloud_engine *engine, const char *name)
{ (void)engine; (void)name; restores++; return CLOUD_OK; }
int cloud_slot_of_path(const char *root, const char *path, char *slot) { (void)root; (void)path; slot[0] = 0; return 1; }
void cloud_note_local_delete(const char *path, const char *slot) { (void)path; (void)slot; notes++; }
static void cloud_pass(int kind) { (void)kind; passes++; }
static long long cloud_now(void *context) { (void)context; return 0; }
#define cloud_log NULL
#define cloud_write_begin NULL
#define cloud_write_end NULL
#define cloud_random NULL
int host_cloud_saves_enabled(void);
'''
    source += functions.replace("NSUserDefaults", "ProbeDefaults")
    source += r'''
#define SET(key, value) [ProbeDefaults.standardUserDefaults setBool:(value) forKey:@key]
#define GET(key) [ProbeDefaults.standardUserDefaults boolForKey:@key]
#define SAYS(text) (!strcmp(host_cloud_saves_status(), text) && \
    [[ProbeDefaults.standardUserDefaults stringForKey:@"cloud_saves_status"] isEqualToString:@text])
static const char *root;
/* a launch of the app, to the end of what it does with iCloud */
static void launch(void) {
    atomic_store(&cloud_active, 0); atomic_store(&cloud_launch_done, 0);
    atomic_store(&cloud_delete_only, 0); atomic_store(&cloud_shows_status, 0);
    cloud_state_path[0] = 0; cloud_queue = nil; cloud_engine = NULL;
    deletions = passes = restores = notes = 0;
    host_cloud_saves_start(root, root);
    if (cloud_queue) dispatch_sync(cloud_queue, ^{});
    assert(!GET("cloud_saves_delete") && !GET("cloud_saves_restore"));
}
int main(int argc, char **argv) { (void)argc; root = argv[1]; @autoreleasepool {
    /* left by a version that kept no note of when: dropped, with saves off and on */
    SET("cloud_saves_delete", YES);
    launch(); assert(!deletions && !passes && SAYS("Off"));
    [ProbeDefaults.standardUserDefaults setObject:nil forKey:@"cloud_saves_seen_on"];
    SET("cloud_saves", YES); SET("cloud_saves_delete", YES);
    launch(); assert(!deletions && passes == 1);
    SET("cloud_saves", NO); launch();

    /* asked for with saves off: the deletion alone, once, and no note of a deleted save for a later pass */
    SET("cloud_saves_delete", YES); SET("cloud_saves_restore", YES);
    launch(); assert(deletions == 1 && !passes && !restores && !atomic_load(&cloud_active) && SAYS("Off"));
    assert(!host_cloud_saves_enabled());
    host_cloud_saves_directory_removed("save"); assert(!notes);
    launch(); assert(!deletions);
    SET("cloud_saves_restore", YES);
    launch(); assert(!restores && !passes && !deletions);

    /* one that fails says so while the setting is off, and is not tried again */
    static const struct { enum cloud_status status; const char *text; } failures[] = {
        { CLOUD_RETRY, "Could not delete. Try again later." }, { CLOUD_NO_ACCOUNT, "Not signed in to iCloud" },
        { CLOUD_QUOTA, "iCloud storage is full" }, { CLOUD_FAILED, "Not available in this build" } };
    for (int i = 0; i < 4; i++) {
        delete_result = failures[i].status;
        SET("cloud_saves_delete", YES);
        launch(); assert(deletions == 1 && !passes);
        assert(!strcmp(host_cloud_saves_status(), failures[i].text));
        assert([[ProbeDefaults.standardUserDefaults stringForKey:@"cloud_saves_status"] isEqualToString:@(failures[i].text)]);
        launch(); assert(!deletions && SAYS("Off"));
    }
    in_container = 0; SET("cloud_saves_delete", YES);
    launch(); assert(!deletions && SAYS("Not available in this build"));
    in_container = 1; delete_result = CLOUD_OK;
    launch(); assert(!deletions && SAYS("Off"));

    /* turned on before it ran, in the game or in the Settings app: dropped, and never run later */
    SET("cloud_saves_delete", YES);
    host_cloud_saves_set_enabled(1); assert(!GET("cloud_saves_delete"));
    launch(); assert(!deletions && passes == 1);
    host_cloud_saves_set_enabled(0); launch();
    SET("cloud_saves_delete", YES); SET("cloud_saves", YES);
    launch(); assert(!deletions && passes == 1);
    launch(); assert(!deletions && passes == 1);
    /* turned off and on again between two launches that both see it on */
    host_cloud_saves_set_enabled(0); SET("cloud_saves_delete", YES); SET("cloud_saves", YES);
    launch(); assert(!deletions && passes == 1);
    /* turned on while the deletion runs: the row says when saves start, not that they are off */
    host_cloud_saves_set_enabled(0); launch();
    SET("cloud_saves_delete", YES); during_deletion = ^{ host_cloud_saves_set_enabled(1); };
    launch(); during_deletion = nil; assert(deletions == 1 && !passes && SAYS("Starts next launch"));

    /* with saves on, as before: the deletion, and the setting goes off */
    launch(); assert(passes == 1);
    host_cloud_saves_directory_removed("save"); assert(notes == 1);
    SET("cloud_saves_restore", YES);
    launch(); assert(restores == 1 && passes == 1);
    SET("cloud_saves_delete", YES);
    launch(); assert(deletions == 1 && !passes && !host_cloud_saves_enabled() && SAYS("Off"));
    /* one that fails stops this run's passes, which would upload again what was to go */
    host_cloud_saves_set_enabled(1); launch(); assert(passes == 1);
    delete_result = CLOUD_RETRY; SET("cloud_saves_delete", YES);
    launch(); assert(deletions == 1 && !passes && !host_cloud_saves_sync_allowed() && SAYS("Could not delete. Try again later."));
    launch(); assert(!deletions && passes == 1);
} return 0; }
'''
    path = tmp_path / "requests.m"
    path.write_text(source)
    binary = tmp_path / "requests"
    subprocess.run(["xcrun", "clang", "-fobjc-arc", "-fblocks", "-I", str(ROOT / "port/runtime"),
                    "-framework", "Foundation", str(path), "-o", str(binary)], check=True)
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"HALO_RUNNER", "HALO_BENCHMARK_SUITE", "HALO_CLOUD_SAVES"}}
    subprocess.run([str(binary), str(tmp_path)], env=environment, check=True)
