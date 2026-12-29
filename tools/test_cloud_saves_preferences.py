"""Run the host's preference and launch gate functions without an iCloud account."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]


needs_foundation = pytest.mark.skipif(sys.platform != "darwin" or not cc.available(apple=True),
                                      reason="Foundation probe requires macOS")

# The start of each probe: an isolated volatile preferences domain, no account or player preferences.
PREAMBLE = r'''
#import <Foundation/Foundation.h>
#include <stdatomic.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HOST_LOG_INFO 0
#define host_logf(...) ((void)0)
static _Atomic int cloud_active;
static dispatch_queue_t cloud_queue;
static dispatch_source_t cloud_timer;
int host_cloud_saves_enabled(void);
@interface ProbeDefaults : NSObject
@property(class, readonly) ProbeDefaults *standardUserDefaults;
- (void)registerDefaults:(NSDictionary *)values;
- (BOOL)boolForKey:(NSString *)key;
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
- (NSString *)stringForKey:(NSString *)key { return stored[key] ?: registered[key]; }
- (void)setBool:(BOOL)value forKey:(NSString *)key { stored[key] = @(value); }
- (void)setObject:(id)value forKey:(NSString *)key { stored[key] = value; }
@end
'''


@needs_foundation
def test_host_requires_opt_in_and_reenable_waits_for_launch(tmp_path):
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    functions = "\n".join(probe_source.function_in(host, name, "host_cloud_saves.m") for name in [
        "cloud_publish", "cloud_stop", "host_cloud_saves_enabled", "cloud_requests_dropped",
        "host_cloud_saves_sync_allowed",
        "host_cloud_saves_set_enabled", "host_cloud_saves_status",
    ])
    # End where the bookkeeping begins. Reaching it represents cloud startup;
    # the rest of startup needs an account and is covered by the Apple builds.
    start = probe_source.function_in(host, "host_cloud_saves_start", "host_cloud_saves.m")
    start = start[:start.index("    /* the bookkeeping")] + "    startup_calls++;\n}"
    source = PREAMBLE + r'''
#define HALO_CLOUD_CONTAINER "unused"
struct cloud_store { int unused; };
static int startup_calls, container_in_profile = 1, store_opens = 1;
static int cloud_profile_has_container(NSString *container) { (void)container; return container_in_profile; }
/* fake: opens or refuses the store as the probe sets per case */
static int host_cloudkit_store(const char *container, struct cloud_store *store) {
    (void)container; (void)store; return store_opens;
}
static int request_stands(NSString *key) { return [NSUserDefaults.standardUserDefaults boolForKey:key]; }
static void requests_make(void) {
    [NSUserDefaults.standardUserDefaults setBool:YES forKey:@"cloud_saves_delete"];
    [NSUserDefaults.standardUserDefaults setBool:YES forKey:@"cloud_saves_restore"];
}
'''.replace("NSUserDefaults", "ProbeDefaults")
    source += (functions + "\n" + start).replace("NSUserDefaults", "ProbeDefaults")
    source += r'''
int main(void) { @autoreleasepool {
    assert(!host_cloud_saves_enabled());
    /* a request made while iCloud saves are off is not kept for the day they are turned on */
    requests_make();
    host_cloud_saves_start("unused", "unused");
    assert(!startup_calls && !host_cloud_saves_enabled());
    if (!getenv("PROBE_SUPPRESS"))
        assert(!request_stands(@"cloud_saves_delete") && !request_stands(@"cloud_saves_restore"));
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

    /* a request that outlives the launch it was made for: a build that cannot use iCloud drops one, and does not leave
       it for a later build that can; a test run touches nothing; a start that goes ahead leaves it to the launch's work */
    for (int i = 0; i < 4; i++) {
        static const int profile[] = { -1, 0, 1, 1 }, store[] = { 1, 1, 0, 1 };
        container_in_profile = profile[i]; store_opens = store[i]; startup_calls = 0;
        requests_make();
        host_cloud_saves_start("unused", "unused");
        int suppressed = getenv("PROBE_SUPPRESS") != NULL, stands = suppressed || i == 3;
        assert(request_stands(@"cloud_saves_delete") == stands && request_stands(@"cloud_saves_restore") == stands);
        assert(startup_calls == (!suppressed && i == 3) && host_cloud_saves_enabled());
    }
} return 0; }
'''
    path = tmp_path / "preferences.m"
    path.write_text(source)
    binary = tmp_path / "preferences"
    cc.build([path], output=binary, apple=True, options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"],
             host_stubs=True)
    # Even this environment value must not opt the player in.
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"HALO_RUNNER", "HALO_BENCHMARK_SUITE", "HALO_CLOUD_SAVES", "PROBE_SUPPRESS"}}
    for overrides in [{"HALO_CLOUD_SAVES": "1"},
                      {"HALO_CLOUD_SAVES": "0", "PROBE_SUPPRESS": "1"},
                      {"HALO_RUNNER": "1", "PROBE_SUPPRESS": "1"},
                      {"HALO_BENCHMARK_SUITE": "quick", "PROBE_SUPPRESS": "1"}]:
        subprocess.run([str(binary)], env={**environment, **overrides}, check=True)


@needs_foundation
def test_a_settings_request_stands_until_it_is_carried_out(tmp_path):
    """The Settings page's recovery rows are the player's requests. One that could not reach iCloud is asked again by
    the next launch, and one that ends with the app is not forgotten halfway. One found by a run that cannot carry it
    out at all is dropped: the class is a request that outlives the launch it was made for."""
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    functions = "\n".join(probe_source.function_in(host, name, "host_cloud_saves.m") for name in [
        "cloud_publish", "cloud_publish_waiting", "cloud_stop", "host_cloud_saves_enabled",
        "cloud_requests_dropped", "cloud_delete_requested",
        "cloud_restore_requested", "cloud_launch"])
    start = probe_source.function_in(host, "host_cloud_saves_start", "host_cloud_saves.m")
    assert probe_source.calls_in_order(start, "cloud_launch()") and "setBool" not in start, "only the launch's work may take a request back"
    source = PREAMBLE + r'''
#include "port/runtime/cloud_saves.h"
#define HOST_LOG_WARN 1
static _Atomic int cloud_launch_done;
static struct cloud_engine *cloud_engine;
static enum cloud_status answer;
static int deletes, restores, passes, asked_during;
static BOOL on(NSString *key) { return [NSUserDefaults.standardUserDefaults boolForKey:key]; }
enum cloud_status cloud_engine_delete_cloud(struct cloud_engine *engine) {
    (void)engine; deletes++; asked_during = on(@"cloud_saves_delete"); return answer;
}
enum cloud_status cloud_engine_restore_copy(struct cloud_engine *engine, const char *unit) {
    (void)engine; (void)unit; restores++; asked_during = on(@"cloud_saves_restore"); return answer;
}
static void cloud_pass(enum cloud_pass pass) { assert(pass == CLOUD_PASS_LAUNCH); passes++; }
'''
    source = (source + functions).replace("NSUserDefaults", "ProbeDefaults")
    source += r'''
static void launch(enum cloud_status status) {
    answer = status; deletes = restores = passes = 0; asked_during = -1;
    atomic_store(&cloud_active, 1); atomic_store(&cloud_launch_done, 0);
    cloud_launch();
    assert(atomic_load(&cloud_launch_done));
}
int main(void) { @autoreleasepool {
    ProbeDefaults *defaults = ProbeDefaults.standardUserDefaults;
    static const enum cloud_status failures[] = { CLOUD_RETRY, CLOUD_NO_ACCOUNT, CLOUD_FAILED };
    [defaults setBool:YES forKey:@"cloud_saves"];
    launch(CLOUD_OK);
    assert(passes == 1 && !deletes && !restores && atomic_load(&cloud_active));

    /* a deletion that fails stands, and nothing more goes up in this run */
    [defaults setBool:YES forKey:@"cloud_saves_delete"];
    for (int i = 0; i < 3; i++) {
        launch(failures[i]);
        assert(deletes == 1 && asked_during == 1 && !passes);
        assert(on(@"cloud_saves_delete") && on(@"cloud_saves") && !atomic_load(&cloud_active));
        assert([[defaults stringForKey:@"cloud_saves_status"] isEqualToString:@"Waiting for iCloud"]);
    }
    launch(CLOUD_OK);
    assert(deletes == 1 && asked_during == 1 && !passes);
    assert(!on(@"cloud_saves_delete") && !on(@"cloud_saves") && !atomic_load(&cloud_active));

    /* a restore is never made twice, and stands only when it could not be made */
    [defaults setBool:YES forKey:@"cloud_saves"];
    [defaults setBool:YES forKey:@"cloud_saves_restore"];
    for (int i = 0; i < 2; i++) {
        launch(failures[i]);
        assert(restores == 1 && asked_during == 0 && passes == 1 && on(@"cloud_saves_restore"));
    }
    launch(CLOUD_OK);
    assert(restores == 1 && passes == 1 && !on(@"cloud_saves_restore"));
    [defaults setBool:YES forKey:@"cloud_saves_restore"];
    launch(CLOUD_NOT_FOUND);
    assert(restores == 1 && passes == 1 && !on(@"cloud_saves_restore"));

    /* sync turned off before the launch's work began: the request is dropped, so that it cannot be carried out on
       the day sync is turned on again, against saves made after it was asked */
    [defaults setBool:YES forKey:@"cloud_saves_delete"];
    [defaults setBool:YES forKey:@"cloud_saves_restore"];
    [defaults setBool:NO forKey:@"cloud_saves"];
    launch(CLOUD_OK);
    assert(!deletes && !restores && !passes && !on(@"cloud_saves_delete") && !on(@"cloud_saves_restore"));
    [defaults setBool:YES forKey:@"cloud_saves"];
    launch(CLOUD_OK);
    assert(!deletes && !restores && passes == 1 && on(@"cloud_saves"));

    /* turned off and on again before the launch's work began: this run does not sync, so the same holds */
    [defaults setBool:YES forKey:@"cloud_saves_delete"];
    [defaults setBool:YES forKey:@"cloud_saves_restore"];
    deletes = restores = passes = 0;
    atomic_store(&cloud_active, 0); atomic_store(&cloud_launch_done, 0);
    cloud_launch();
    assert(!deletes && !restores && !passes && atomic_load(&cloud_launch_done));
    assert(!on(@"cloud_saves_delete") && !on(@"cloud_saves_restore") && on(@"cloud_saves"));
} return 0; }
'''
    path = tmp_path / "requests.m"
    path.write_text(source)
    binary = tmp_path / "requests"
    cc.build([path], output=binary, apple=True, includes=["."],
             options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"], host_stubs=True)
    subprocess.run([str(binary)], check=True)
