"""Run the host's preference and launch gate functions without an iCloud account."""
import os
import re
from pathlib import Path
import subprocess
import sys

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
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
#include "port/ios/host/host_player_text.h"
#define HOST_LOG_INFO 0
#define SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT 0x1
#define SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT 0x2
#define host_logf(...) ((void)0)
static _Atomic int cloud_active;
static dispatch_queue_t cloud_queue;
static dispatch_source_t cloud_timer;
int host_cloud_saves_enabled(void);
@interface ProbeDefaults : NSObject
@property(class, readonly) ProbeDefaults *standardUserDefaults;
- (void)registerDefaults:(NSDictionary *)values;
- (id)objectForKey:(NSString *)key;
- (BOOL)boolForKey:(NSString *)key;
- (NSString *)stringForKey:(NSString *)key;
- (void)setBool:(BOOL)value forKey:(NSString *)key;
- (void)setObject:(id)value forKey:(NSString *)key;
- (NSDictionary *)dictionaryForKey:(NSString *)key;
- (void)removeObjectForKey:(NSString *)key;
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
- (id)objectForKey:(NSString *)key { return stored[key] ?: registered[key]; }
- (BOOL)boolForKey:(NSString *)key { return [(stored[key] ?: registered[key]) boolValue]; }
- (NSString *)stringForKey:(NSString *)key { return stored[key] ?: registered[key]; }
- (void)setBool:(BOOL)value forKey:(NSString *)key { stored[key] = @(value); }
- (void)setObject:(id)value forKey:(NSString *)key { stored[key] = value; }
- (NSDictionary *)dictionaryForKey:(NSString *)key { return stored[key] ?: registered[key]; }
- (void)removeObjectForKey:(NSString *)key { [stored removeObjectForKey:key]; }
@end
'''


@needs_foundation
def test_host_defaults_on_keeps_explicit_off_and_stays_quiet_without_account(tmp_path):
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    functions = "\n".join(probe_source.function_in(host, name, "host_cloud_saves.m") for name in [
        "cloud_publish", "cloud_seen_on", "cloud_clear_requests", "cloud_publish_state", "cloud_stop",
        "host_cloud_saves_enabled", "cloud_take_requests", "host_cloud_saves_sync_allowed",
        "host_cloud_saves_set_enabled", "host_cloud_saves_status", "cloud_answer_turns_off",
        "cloud_answer_from_button", "cloud_default_flags",
    ])
    # End where the bookkeeping begins. Reaching it represents cloud startup;
    # the rest of startup needs an account and is covered by the Apple builds.
    start = probe_source.function_in(host, "host_cloud_saves_start", "host_cloud_saves.m")
    # What decides whether the run syncs comes after it, and runs here too: a
    # run made only to delete must not. The probe notes it and clears it.
    syncing = probe_source.block_in(start, "if (syncs)", "host_cloud_saves_start")
    start = start[:start.index("    /* the bookkeeping")] + "    startup_calls++;\n    " + syncing + \
        "\n    started_syncing = atomic_exchange(&cloud_active, 0);\n}"
    source = PREAMBLE + r'''
#define HALO_CLOUD_CONTAINER "unused"
#include "port/runtime/cloud_saves.h"
#include "port/ios/host/host_fixed_date.h"
/* every dialog the host can show goes through cloud_ask: a call from the probed code is counted */
static int questions;
__attribute__((unused)) static int cloud_ask(NSString *message, const char *first, const char *second) {
    (void)message; (void)first; (void)second; questions++; return 0;
}
static struct cloud_engine *cloud_engine;
int cloud_engine_synced_slots(const struct cloud_engine *engine) { (void)engine; return 0; }
static int startup_calls, container_in_profile = 1, store_opens = 1;
static int cloud_delete_only, started_syncing;
static _Atomic int cloud_shows_status;
static char cloud_save_root[1024], cloud_state_path[1100];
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
    ProbeDefaults *defaults = ProbeDefaults.standardUserDefaults;
    int suppressed = getenv("PROBE_SUPPRESS") != NULL;
    /* an update from a build where saves started off: the off the player chose there is stored before this build
       registers its own default, and stays; one that only had the old default stored nothing and is a fresh install */
    if (getenv("PROBE_UPDATE")) {
        [defaults setBool:NO forKey:@"cloud_saves"];
        for (int launches = 0; launches < 2; launches++) {
            host_cloud_saves_start("unused", "unused");
            assert(!host_cloud_saves_enabled() && !startup_calls && !host_cloud_saves_sync_allowed() && !questions);
            assert(!strcmp(host_cloud_saves_status(), "Off"));
        }
        return 0;
    }
    /* a fresh install: on before anything is registered, and startup goes ahead and syncs */
    assert(host_cloud_saves_enabled());
    host_cloud_saves_start("unused", "unused");
    assert(host_cloud_saves_enabled() && startup_calls == !suppressed && started_syncing == !suppressed && !cloud_delete_only);
    assert(![defaults objectForKey:@"cloud_saves"] || [[defaults objectForKey:@"cloud_saves"] boolValue]);
    /* the registered defaults: the switch and the status line agree (a run that syncs has already published its own status) */
    assert([[defaults objectForKey:@"cloud_saves"] boolValue] == CLOUD_SAVES_DEFAULT_ON);
    assert(!suppressed || !strcmp([[defaults objectForKey:@"cloud_saves_status"] UTF8String], "Starts next launch"));
    /* a question nobody answered turns nothing off; a pressed first button does */
    assert(!cloud_answer_turns_off(CLOUD_NO_ANSWER) && !cloud_answer_turns_off(1) && cloud_answer_turns_off(0));
    /* Escape, Return or closing either dialog reports no button (SDL gives -1): never an answer, so saves stay on */
    assert(cloud_answer_from_button(-1) == CLOUD_NO_ANSWER && !cloud_answer_turns_off(cloud_answer_from_button(-1)));
    assert(cloud_answer_from_button(0) == 0 && cloud_answer_from_button(1) == 1);
    /* two buttons: neither key defaults to the off button; a lone OK still dismisses with either key */
    assert(cloud_default_flags(1) == 0);
    assert(cloud_default_flags(0) == (SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT | SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT));
    /* no iCloud account: a status line, never a question */
    atomic_store(&cloud_active, 1);
    cloud_publish_state(CLOUD_STATE_NO_ACCOUNT);
    assert(!strcmp(host_cloud_saves_status(), "Not signed in to iCloud") && !questions);
    /* the player turns it off: kept off by every later launch */
    host_cloud_saves_set_enabled(0);
    assert(!host_cloud_saves_enabled() && !strcmp(host_cloud_saves_status(), "Off"));
    /* iCloud saves off, by which requests were made: only a delete goes on to iCloud, and that run does not sync. A restore
       is not kept for the day they are turned on, and with nothing to delete the run has no business with iCloud */
    for (int asked = 0; asked < 4; asked++) {
        int deletes = !suppressed && (asked & 1);
        startup_calls = started_syncing = 0;
        [ProbeDefaults.standardUserDefaults setBool:(asked & 1) != 0 forKey:@"cloud_saves_delete"];
        [ProbeDefaults.standardUserDefaults setBool:(asked & 2) != 0 forKey:@"cloud_saves_restore"];
        host_cloud_saves_start("unused", "unused");
        assert(startup_calls == deletes && cloud_delete_only == deletes && !started_syncing);
        assert(!host_cloud_saves_enabled() && !atomic_load(&cloud_active) && !host_cloud_saves_sync_allowed());
        assert(request_stands(@"cloud_saves_delete") == (suppressed && (asked & 1)));
        assert(request_stands(@"cloud_saves_restore") == (suppressed && (asked & 2)));
        assert(!strcmp(host_cloud_saves_status(), "Off"));
        cloud_delete_only = 0;
    }
    [ProbeDefaults.standardUserDefaults setBool:NO forKey:@"cloud_saves_delete"];
    [ProbeDefaults.standardUserDefaults setBool:NO forKey:@"cloud_saves_restore"];
    startup_calls = 0;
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
    startup_calls = 0;
    /* turned back on: waits for the next launch, which starts it */
    host_cloud_saves_set_enabled(1);
    assert(host_cloud_saves_enabled() && !atomic_load(&cloud_active) && !host_cloud_saves_sync_allowed());
    assert(!strcmp(host_cloud_saves_status(), "Starts next launch"));
    /* the stored "Off" is recognized by its flag, not by its words: this one was stored in another language */
    [NSUserDefaults.standardUserDefaults setObject:@"Aus" forKey:@"cloud_saves_status"];
    assert(!strcmp(host_cloud_saves_status(), "Starts next launch"));
    host_cloud_saves_start("unused", "unused");
    assert(startup_calls == !suppressed);
    /* the sync latch stays closed once the player turned it off during a session */
    atomic_store(&cloud_active, 1);
    [defaults setBool:NO forKey:@"cloud_saves"];
    assert(!host_cloud_saves_sync_allowed());
    [defaults setBool:YES forKey:@"cloud_saves"];
    assert(!host_cloud_saves_sync_allowed());

    /* a request is gone once a launch has looked at it, whether the build can use iCloud or not; a test run touches
       nothing */
    for (int i = 0; i < 8; i++) {
        static const int profile[] = { -1, 0, 1, 1 }, store[] = { 1, 1, 0, 1 };
        int saves_on = i < 4;
        container_in_profile = profile[i % 4]; store_opens = store[i % 4]; startup_calls = started_syncing = 0; cloud_delete_only = 0;
        [ProbeDefaults.standardUserDefaults setBool:saves_on forKey:@"cloud_saves"];
        [ProbeDefaults.standardUserDefaults setBool:saves_on forKey:@"cloud_saves_seen_on"];
        requests_make();
        host_cloud_saves_start("unused", "unused");
        int goes_on = i % 4 == 3;
        assert(request_stands(@"cloud_saves_delete") == suppressed);
        assert(request_stands(@"cloud_saves_restore") == suppressed);
        assert(startup_calls == (!suppressed && goes_on) && host_cloud_saves_enabled() == saves_on);
        assert(cloud_delete_only == (!suppressed && !saves_on));
        assert(started_syncing == (!suppressed && goes_on && saves_on));
    }
    assert(!questions);
} return 0; }
'''
    path = tmp_path / "preferences.m"
    path.write_text(source)
    binary = tmp_path / "preferences"
    cc.build([path], output=binary, apple=True, includes=[str(ROOT), str(ROOT / "port/runtime")],
             options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"], host_stubs=True)
    # Test runs stay off whatever the preference says; the simulator's opt-in value changes nothing here.
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"HALO_RUNNER", "HALO_BENCHMARK_SUITE", "HALO_CLOUD_SAVES", "PROBE_SUPPRESS",
                               "PROBE_UPDATE"}}
    for overrides in [{"HALO_CLOUD_SAVES": "1"}, {"PROBE_UPDATE": "1"},
                      {"HALO_CLOUD_SAVES": "0", "PROBE_SUPPRESS": "1"},
                      {"HALO_RUNNER": "1", "PROBE_SUPPRESS": "1"},
                      {"HALO_BENCHMARK_SUITE": "quick", "PROBE_SUPPRESS": "1"}]:
        subprocess.run([str(binary)], env={**environment, **overrides}, check=True)


@needs_foundation
def test_deletion_is_noted_by_every_launch_of_a_device_that_has_synced(tmp_path):
    """The profile's folder goes while this launch syncs, or not: the next one that syncs has to know. A device that never
    synced and a test run leave no file behind."""
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    engine = (ROOT / "port/runtime/cloud_saves.c").read_text()
    functions = "\n".join(probe_source.function_in(host, name, "host_cloud_saves.m") for name in [
        "cloud_publish", "host_cloud_saves_enabled", "cloud_seen_on", "cloud_clear_requests", "cloud_take_requests",
        "host_cloud_saves_directory_removed"])
    slots = "\n".join(probe_source.function_in(engine, name, "cloud_saves.c") for name in [
        "cloud_slot_id_valid", "slot_directory", "cloud_slot_of_path"])
    start = probe_source.function_in(host, "host_cloud_saves_start", "host_cloud_saves.m")
    start = start[:start.index("    /* the bookkeeping")] + "    cloud_engine = (struct cloud_engine *)&opened;\n}"
    source = PREAMBLE + r'''
#define HALO_CLOUD_CONTAINER "unused"
#include "port/runtime/cloud_saves.h"
#include <ctype.h>
#include <strings.h>
#include <unistd.h>
static int opened, container_in_profile = 1, store_opens = 1, cloud_delete_only, notes;
static _Atomic int cloud_shows_status;
static struct cloud_engine *cloud_engine;
static char cloud_save_root[1024], cloud_state_path[1100], noted[CLOUD_SLOT_ID_SIZE];
static int cloud_profile_has_container(NSString *container) { (void)container; return container_in_profile; }
/* fake: whether iCloud's store opens, which the case chooses */
static int host_cloudkit_store(const char *container, struct cloud_store *store) {
    (void)container; (void)store; return store_opens;
}
void cloud_note_local_delete(const char *state_path, const char *slot) {
    assert(!strcmp(state_path, cloud_state_path));
    snprintf(noted, sizeof(noted), "%s", slot);
    notes++;
}
''' + slots + "\n" + (functions + "\n" + start).replace("NSUserDefaults", "ProbeDefaults") + r'''
int main(int argc, char **argv) { @autoreleasepool {
    assert(argc == 7);
    assert(!atomic_load(&cloud_active));
    const char *data = argv[1], *saves = argv[2];
    char profile[1200];
    [ProbeDefaults.standardUserDefaults setBool:atoi(argv[3]) forKey:@"cloud_saves"];
    [ProbeDefaults.standardUserDefaults setBool:atoi(argv[3]) forKey:@"cloud_saves_seen_on"];
    [ProbeDefaults.standardUserDefaults setBool:atoi(argv[4]) forKey:@"cloud_saves_delete"];
    container_in_profile = atoi(argv[5]);
    store_opens = atoi(argv[6]);
    host_cloud_saves_start(data, saves);
    slot_directory(saves, "0123456789AB", profile, sizeof(profile));
    host_cloud_saves_directory_removed(profile);
    assert(!notes || !strcmp(noted, "0123456789AB"));
    host_cloud_saves_directory_removed(saves);          /* not a profile's folder */
    printf("%d %d", notes, cloud_engine != NULL);
} return 0; }
'''
    path = tmp_path / "deletion.m"
    path.write_text(source)
    binary = tmp_path / "deletion"
    cc.build([path], output=binary, apple=True, includes=[str(ROOT), str(ROOT / "port/runtime")],
             options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"], host_stubs=True)
    plain = {key: value for key, value in os.environ.items()
             if key not in {"HALO_RUNNER", "HALO_BENCHMARK_SUITE", "HALO_CLOUD_SAVES"}}

    def launch(name, synced, saves=1, delete=0, container=1, store=1, **environment):
        data = tmp_path / name
        (data / "cloud-saves").mkdir(parents=True)
        if synced:
            (data / "cloud-saves/state").write_text("state")
        out = subprocess.run([str(binary), str(data), str(data / "saves"), *map(str, (saves, delete, container, store))],
                             env={**plain, **environment}, check=True, capture_output=True, text=True).stdout
        return tuple(map(int, out.split()))

    # (deletions noted, whether the launch went on to iCloud)
    assert launch("syncing", True) == (1, 1)
    assert launch("first-sync", False) == (1, 1)
    launches = {
        "off": ({"saves": 0}, 0), "unsigned": ({"container": 0}, 0), "unknown": ({"container": -1}, 0),
        "no-store": ({"store": 0}, 0), "delete-only": ({"saves": 0, "delete": 1}, 1)}
    for name, (options, goes_on) in launches.items():
        assert launch(name, True, **options) == (1, goes_on), name
        assert launch(name + "-never-synced", False, **options) == (0, goes_on), name
    for name, environment in {"runner": {"HALO_RUNNER": "1"}, "benchmark": {"HALO_BENCHMARK_SUITE": "quick"},
                              "asked-off": {"HALO_CLOUD_SAVES": "0"}}.items():
        assert launch(name, True, **environment) == (0, 0), name


@needs_foundation
def test_a_settings_request_runs_at_the_next_launch_or_never(tmp_path):
    """Whole launches, from the start of iCloud saves to the end of the launch's work, over the same stored settings."""
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    functions = "\n".join(probe_source.function_in(host, name, "host_cloud_saves.m") for name in [
        "cloud_publish", "cloud_seen_on", "cloud_clear_requests", "cloud_stop", "host_cloud_saves_enabled",
        "host_cloud_saves_sync_allowed", "host_cloud_saves_set_enabled", "host_cloud_saves_status",
        "cloud_take_requests", "cloud_publish_delete_failure", "cloud_delete_syncing", "cloud_delete_while_off",
        "cloud_launch", "host_cloud_saves_start", "host_cloud_saves_directory_removed"])
    # the engine is replaced by counters; cloud_saves_probe.c covers the deletion itself
    source = PREAMBLE + r"""
#include "port/runtime/cloud_saves.h"
#define HOST_LOG_WARN 1
#define HALO_CLOUD_CONTAINER "probe"
#define HALO_GUEST_SHA256 "probe"
#define HALO_PORT_GAME_STATE_SIZE 1
#define HALO_PORT_SAVED_GAME_VERSION 1
#define HALO_PORT_NETWORK_VERSION 1
#define HALO_NATIVE_MAC 1
#define cloud_log NULL
#define cloud_write_begin NULL
#define cloud_write_end NULL
#define cloud_slot_removing NULL
#define cloud_random NULL
static _Atomic int cloud_launch_done, cloud_shows_status;
static int cloud_delete_only, in_container = 1, store_opens = 1, engine_opens = 1, deletions, passes, restores, notes;
static char cloud_save_root[1024], cloud_state_path[1100];
static struct cloud_engine *cloud_engine;
static enum cloud_status delete_result, restore_result;
static void (^during_deletion)(void);
static int cloud_profile_has_container(NSString *name) { (void)name; return in_container; }
/* fake: whether the store opens is what each case sets */
static int host_cloudkit_store(const char *name, struct cloud_store *store) {
    (void)name; memset(store, 0, sizeof(*store)); return store_opens;
}
static NSString *host_app_version_description(void) { return @"probe"; }
struct cloud_engine *cloud_engine_create(const struct cloud_config *config, const struct cloud_store *store) {
    (void)config; (void)store; return engine_opens ? (struct cloud_engine *)&deletions : NULL;
}
enum cloud_status cloud_engine_delete_cloud(struct cloud_engine *engine) {
    (void)engine; deletions++; if (during_deletion) during_deletion(); return delete_result;
}
enum cloud_status cloud_engine_restore_copy(struct cloud_engine *engine, const char *unit) {
    (void)engine; (void)unit; restores++; return restore_result;
}
int cloud_slot_of_path(const char *root, const char *path, char slot[CLOUD_SLOT_ID_SIZE]) {
    (void)root; (void)path; slot[0] = 0; return 1;
}
void cloud_note_local_delete(const char *path, const char *slot) { (void)path; (void)slot; notes++; }
static void cloud_pass(enum cloud_pass pass) { assert(pass == CLOUD_PASS_LAUNCH); passes++; }
static long long cloud_now(void *context) { (void)context; return 0; }
""" + functions + r"""
#define SET(key, value) [NSUserDefaults.standardUserDefaults setBool:(value) forKey:@key]
#define CLEAR(key) [NSUserDefaults.standardUserDefaults removeObjectForKey:@key]
#define GET(key) [NSUserDefaults.standardUserDefaults boolForKey:@key]
#define SAYS(text) (!strcmp(host_cloud_saves_status(), text) && \
    [[NSUserDefaults.standardUserDefaults stringForKey:@"cloud_saves_status"] isEqualToString:@text])
#define LATER "Could not delete. Try again later."
static const char *root;
/* a launch of the app, to the end of what it does with iCloud */
static void launch(void) {
    /* the last launch's process is gone: nothing it left on its queue (cloud_stop) may run in this one */
    if (cloud_queue) dispatch_sync(cloud_queue, ^{});
    atomic_store(&cloud_active, 0); atomic_store(&cloud_launch_done, 0);
    atomic_store(&cloud_shows_status, 0); cloud_delete_only = 0;
    cloud_state_path[0] = 0; cloud_queue = nil; cloud_engine = NULL;
    deletions = passes = restores = notes = 0;
    host_cloud_saves_start(root, root);
    if (cloud_queue) { dispatch_sync(cloud_queue, ^{}); assert(atomic_load(&cloud_launch_done)); }
    /* taken by the launch, whatever became of them */
    assert(!GET("cloud_saves_delete") && !GET("cloud_saves_restore"));
}
static void ask(void) { SET("cloud_saves_delete", YES); SET("cloud_saves_restore", YES); }
int main(int argc, char **argv) { (void)argc; root = argv[1]; @autoreleasepool {
    /* 0.6.25 or 0.6.26 to this version: those kept no note of when. Dropped, with saves never touched (on here),
       turned on there, and turned off there; and the next request, made in this version, runs */
    for (int saves = -1; saves <= 1; saves++) {
        CLEAR("cloud_saves_seen_on"); CLEAR("cloud_saves");
        if (saves >= 0) SET("cloud_saves", saves);
        ask();
        launch(); assert(!deletions && !restores && passes == (saves != 0) && host_cloud_saves_enabled() == (saves != 0));
        launch(); assert(!deletions && !restores);
        SET("cloud_saves_delete", YES);
        launch(); assert(deletions == 1);
    }
    /* 0.6.27 to this version, saves never touched: off there, on here by default, so the request is older than that */
    CLEAR("cloud_saves"); SET("cloud_saves_seen_on", NO); ask();
    launch(); assert(host_cloud_saves_enabled() && !deletions && !restores && passes == 1);
    launch(); assert(!deletions && passes == 1);
    /* 0.6.27 to this version, saves on in both: it is the first launch after the request, which runs, once */
    SET("cloud_saves", YES); SET("cloud_saves_seen_on", YES); SET("cloud_saves_delete", YES);
    launch(); assert(deletions == 1 && !passes && !host_cloud_saves_enabled() && SAYS("Off"));
    launch(); assert(!deletions && !passes && SAYS("Off"));

    /* asked for with saves off: the deletion alone, once, saves stay off, and no note of a deleted save for a later pass */
    ask();
    launch(); assert(deletions == 1 && !passes && !restores && !atomic_load(&cloud_active) && SAYS("Off"));
    assert(!host_cloud_saves_enabled());
    SET("cloud_saves_restore", YES);
    launch(); assert(!restores && !passes && !deletions);

    /* one that fails says so, with saves off and on; nothing is uploaded in that run; it is not tried again */
    static const struct { enum cloud_status status; const char *text; } failures[] = {
        { CLOUD_RETRY, LATER }, { CLOUD_CHANGED, LATER }, { CLOUD_NOT_FOUND, LATER },
        { CLOUD_NO_ACCOUNT, "Not signed in to iCloud" }, { CLOUD_QUOTA, "iCloud storage is full" },
        { CLOUD_FAILED, "Not available in this build" } };
    for (int i = 0; i < 12; i++) {
        int saves = i >= 6;
        host_cloud_saves_set_enabled(saves); launch();
        delete_result = failures[i % 6].status;
        SET("cloud_saves_delete", YES);
        launch(); assert(deletions == 1 && !passes && !host_cloud_saves_sync_allowed() && host_cloud_saves_enabled() == saves);
        assert(!strcmp(host_cloud_saves_status(), failures[i % 6].text));
        assert([[NSUserDefaults.standardUserDefaults stringForKey:@"cloud_saves_status"] isEqualToString:@(failures[i % 6].text)]);
        for (int later = 0; later < 2; later++) { launch(); assert(!deletions && passes == saves); }
    }
    /* so does one that cannot reach iCloud at all */
    for (int i = 0; i < 3; i++) {
        host_cloud_saves_set_enabled(0); launch();
        delete_result = CLOUD_OK; in_container = i != 0; store_opens = i != 1; engine_opens = i != 2;
        SET("cloud_saves_delete", YES);
        launch(); assert(!deletions && SAYS("Not available in this build"));
        in_container = store_opens = engine_opens = 1;
        launch(); assert(!deletions && SAYS("Off"));
    }

    /* turned on before it ran, in the game or in the Settings app: dropped, and never run later */
    SET("cloud_saves_delete", YES);
    host_cloud_saves_set_enabled(1); assert(!GET("cloud_saves_delete"));
    launch(); assert(!deletions && passes == 1);
    host_cloud_saves_set_enabled(0); launch();
    SET("cloud_saves_delete", YES); SET("cloud_saves", YES);
    launch(); assert(!deletions && passes == 1);
    launch(); assert(!deletions && passes == 1);
    /* turned off and on again between two launches that both see them on: in the game, and in the Settings app with the
       game looking in between */
    host_cloud_saves_set_enabled(0); SET("cloud_saves_delete", YES); SET("cloud_saves", YES);
    launch(); assert(!deletions && passes == 1);
    SET("cloud_saves", NO); assert(!host_cloud_saves_sync_allowed());
    SET("cloud_saves_delete", YES); SET("cloud_saves", YES);
    launch(); assert(!deletions && passes == 1);
    /* asked for during play, then turned on again in the game: the later choice stands */
    SET("cloud_saves_delete", YES); host_cloud_saves_set_enabled(0); host_cloud_saves_set_enabled(1);
    launch(); assert(!deletions && passes == 1);
    /* asked for during play, then turned off: it still goes at the next launch, which syncs nothing */
    SET("cloud_saves_delete", YES); host_cloud_saves_set_enabled(0);
    launch(); assert(deletions == 1 && !passes && !host_cloud_saves_enabled());

    /* turned on while the deletion runs: the row says when saves start, not that they are off, and they do */
    SET("cloud_saves_delete", YES); during_deletion = ^{ host_cloud_saves_set_enabled(1); };
    launch(); assert(deletions == 1 && !passes && SAYS("Starts next launch"));
    /* the same with saves on, turned off and on again while it runs */
    SET("cloud_saves_delete", YES);
    during_deletion = ^{ host_cloud_saves_set_enabled(0); host_cloud_saves_set_enabled(1); };
    launch(); during_deletion = nil;
    assert(deletions == 1 && !passes && host_cloud_saves_enabled() && !host_cloud_saves_sync_allowed());
    assert(SAYS("Starts next launch"));

    /* a restore runs once, before the pass, whether it finds anything or not */
    launch(); assert(!deletions && passes == 1);
    host_cloud_saves_directory_removed("save"); assert(notes == 1);
    for (int i = 0; i < 2; i++) {
        restore_result = i ? CLOUD_RETRY : CLOUD_OK;
        SET("cloud_saves_restore", YES);
        launch(); assert(restores == 1 && passes == 1);
        launch(); assert(!restores && passes == 1);
    }
    /* asked for together: the deletion only */
    ask();
    launch(); assert(deletions == 1 && !restores && !passes && !host_cloud_saves_enabled() && SAYS("Off"));
} return 0; }
"""
    path = tmp_path / "requests.m"
    path.write_text(source.replace("NSUserDefaults", "ProbeDefaults"))
    binary = tmp_path / "requests"
    cc.build([path], output=binary, apple=True, includes=[str(ROOT), str(ROOT / "port/runtime")],
             options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"], host_stubs=True)
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"HALO_RUNNER", "HALO_BENCHMARK_SUITE", "HALO_CLOUD_SAVES"}}
    subprocess.run([str(binary), str(tmp_path)], env=environment, check=True)


def _c_bool(expression, **names):
    """evaluate a small C boolean expression (||, &&, !, identifiers, calls without arguments)"""
    python = expression.replace("||", " or ").replace("&&", " and ")
    python = re.sub(r"!(?!=)", " not ", python)
    python = re.sub(r"\b(\w+)\(\)", r"\1", python)
    return bool(eval(python, {"__builtins__": {}}, names))  # noqa: S307 - our own source, names given


def test_every_place_that_states_the_cloud_saves_default_agrees():
    """the setting's default is stated in five places: the host's fallback for an unset preference, the
    registered default, the Settings.bundle switch, the menu's DEFAULTS reset and a release policy; all of them say on"""
    from tools import release_validation, settings_bundle

    header = ROOT / "port/runtime/cloud_saves.h"
    registered_default = probe_source.constant(header, "CLOUD_SAVES_DEFAULT_ON")
    host_file = ROOT / "port/ios/host/host_cloud_saves.m"
    # the host states the default only through the shared constant
    fallback = probe_source.function(host_file, "host_cloud_saves_enabled")
    registered = probe_source.function(host_file, "host_cloud_saves_start")
    assert "CLOUD_SAVES_DEFAULT_ON" in fallback and "CLOUD_SAVES_DEFAULT_ON" in registered

    switch = next(row for row in settings_bundle.CLOUD_ROWS if row.get("Key") == "cloud_saves")

    menu = probe_source.function(ROOT / "port/linux/game/menu_functions.c", "setting_text")
    reset = re.search(r'"host\.cloud_saves"\)\)\s*\{\s*snprintf\(text, size, "%s", (.+?) \? "true" : "false"\);', menu)
    assert reset, "menu_functions.c no longer states the default where this test looks"
    # DEFAULTS asks with default_value set; the answer must not depend on the player's current setting
    menu_default = {_c_bool(reset.group(1), default_value=True, host_sdl_cloud_saves_enabled=current)
                    for current in (False, True)}
    assert len(menu_default) == 1

    defaults = {
        "host fallback and registered default": bool(int(registered_default)),
        "Settings.bundle": switch["DefaultValue"] is True,
        "menu DEFAULTS": menu_default.pop(),
        "a release policy that does not say": release_validation.CLOUD_SAVES_POLICY_DEFAULT == "on",
    }
    assert set(defaults.values()) == {True}, defaults


def before_game_source(main):
    """What a launch does before the game starts, whole: the wait for iCloud and the questions after it. The test plays
    the clock, the engine's notices and the message box."""
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    constants = "\n".join(probe_source.macro_in(host, name, "host_cloud_saves.m") for name in [
        "CLOUD_SCAN_SECONDS", "CLOUD_WAIT_SECONDS", "CLOUD_WAIT_EMPTY_SECONDS", "CLOUD_ANSWER_SECONDS"])
    functions = "\n".join(probe_source.function_in(host, name, "host_cloud_saves.m") for name in [
        "cloud_publish", "cloud_seen_on", "cloud_stop", "host_cloud_saves_enabled", "host_cloud_saves_sync_allowed",
        "cloud_wait",
        "cloud_answer_turns_off", "cloud_default_flags", "cloud_answer_from_button", "cloud_ask", "cloud_show_notices",
        "host_cloud_saves_before_game"])
    source = PREAMBLE + r'''
#define HALO_NATIVE_MAC 1
#import <AppKit/AppKit.h>
#include <pthread.h>
#include <unistd.h>
#include "port/runtime/cloud_saves.h"
#define HOST_LOG_WARN 1
static _Atomic int cloud_launch_done, cloud_shows_status;
static struct cloud_engine *cloud_engine;
static pthread_mutex_t cloud_gate = PTHREAD_MUTEX_INITIALIZER;
static int cloud_game_started;
static char cloud_save_root[8] = "unused";

/* the clock moves only while iCloud is stuck, by a twentieth of a second each time it is read or the run loop turns */
static _Atomic int stuck, ticks;
static CFAbsoluteTime clock_read(void) { if (stuck) ticks++; return ticks * 0.05; }
static CFRunLoopRunResult loop_turned(void) { if (stuck) ticks++; else usleep(1000); return kCFRunLoopRunTimedOut; }
#define CFAbsoluteTimeGetCurrent() clock_read()
#define CFRunLoopRunInMode(...) loop_turned()

static int local_slots;
int cloud_local_slot_count(const char *root) { (void)root; return local_slots; }
static struct cloud_notice waiting_notice;
static int notices, answers, answered, done, restores, passes;
int cloud_engine_notice(const struct cloud_engine *engine, struct cloud_notice *notice) {
    (void)engine; if (notices) *notice = waiting_notice; return notices;
}
void cloud_engine_notice_done(struct cloud_engine *engine) { (void)engine; done++; notices = 0; }
void cloud_engine_answer(struct cloud_engine *engine, int carry_on) {
    (void)engine; answers++; answered = carry_on; notices = 0;
}
enum cloud_status cloud_engine_restore_copy(struct cloud_engine *engine, const char *unit) {
    (void)engine; (void)unit; restores++; return CLOUD_OK;
}
static void cloud_pass(enum cloud_pass pass) { assert(pass == CLOUD_PASS_LAUNCH); passes++; }
static void cloud_scan(void (^then)(void)) { (void)then; }
static NSString *cloud_describe(const struct cloud_summary *summary, BOOL here, BOOL game) {
    (void)summary; (void)here; (void)game; return @"";
}

typedef struct { int flags, buttonID; const char *text; } SDL_MessageBoxButtonData;
typedef struct { int flags; void *window; const char *title, *message; int numbuttons;
    const SDL_MessageBoxButtonData *buttons; const void *colors; } SDL_MessageBoxData;
#define SDL_MESSAGEBOX_INFORMATION 0
#define SDL_GetError() ""
void gpu_metal_frame_deadline_leave(void);
static int boxes, box_works, box_presses;
static bool SDL_ShowMessageBox(const SDL_MessageBoxData *box, int *pressed) {
    boxes++;
    /* with two buttons no key may press either of them */
    if (box->numbuttons == 2) assert(!box->buttons[0].flags && !box->buttons[1].flags);
    if (box_works) *pressed = box_presses;
    return box_works;
}
''' + constants + "\n" + functions + r'''
static void begin(void) {
    [NSUserDefaults.standardUserDefaults removeObjectForKey:@"cloud_saves"];
    atomic_store(&cloud_active, 1); atomic_store(&cloud_launch_done, 1); cloud_game_started = 0;
    stuck = ticks = notices = answers = done = restores = passes = boxes = 0; answered = 99;
}
'''
    return (source + main).replace("NSUserDefaults.", "ProbeDefaults.")


def run_before_game(tmp_path, main):
    path = tmp_path / "before_game.m"
    path.write_text(before_game_source(main))
    binary = tmp_path / "before_game"
    cc.build([path], output=binary, apple=True, includes=["."],
             options=["-fobjc-arc", "-fblocks", "-framework", "AppKit"], host_stubs=True)
    subprocess.run([str(binary)], check=True, timeout=PROBE_RUN_SECONDS)


@needs_foundation
def test_a_launch_waits_for_a_stuck_icloud_only_so_long(tmp_path):
    """iCloud never answers: the game starts after at most 3 s with saves on the device and 5 s on a new one, from
    either thread, and asks nothing. An answer already here costs no wait."""
    run_before_game(tmp_path, r'''
static void waits(int slots, double most) {
    begin(); local_slots = slots;
    notices = 1; waiting_notice.kind = CLOUD_NOTICE_ACCOUNT_CHANGED;
    atomic_store(&cloud_launch_done, 0); stuck = 1;
    dispatch_semaphore_t held = dispatch_semaphore_create(0);
    dispatch_async(cloud_queue, ^{ dispatch_semaphore_wait(held, DISPATCH_TIME_FOREVER); });   /* the launch pass */
    host_cloud_saves_before_game();
    double waited = ticks * 0.05;
    stuck = 0;
    assert(waited >= 1 && waited <= most + 0.2);
    assert(cloud_game_started && !boxes && !answers && host_cloud_saves_enabled() && atomic_load(&cloud_active));
    dispatch_semaphore_signal(held);
    dispatch_sync(cloud_queue, ^{});
}
int main(void) { @autoreleasepool {
    cloud_queue = dispatch_queue_create("probe", DISPATCH_QUEUE_SERIAL);
    waits(1, 3); waits(0, 5);
    __block _Atomic int finished = 0;
    [NSThread detachNewThreadWithBlock:^{ waits(1, 3); waits(0, 5); atomic_store(&finished, 1); }];
    while (!atomic_load(&finished)) usleep(1000);
    begin(); local_slots = 0;
    host_cloud_saves_before_game();
    assert(cloud_game_started && !ticks && !boxes);
    /* off, or no account when the run started: straight into the game */
    begin(); atomic_store(&cloud_active, 0); atomic_store(&cloud_launch_done, 0); stuck = 1;
    host_cloud_saves_before_game();
    assert(!ticks && !boxes);
} return 0; }
''')


@needs_foundation
def test_a_question_nobody_answered_stores_nothing(tmp_path):
    """Escape, closing the box and a box that could not be shown are not answers: the switch is not written, the engine
    is told nothing and saves stay on. Only the two buttons decide."""
    run_before_game(tmp_path, r'''
int main(void) { @autoreleasepool {
    cloud_queue = dispatch_queue_create("probe", DISPATCH_QUEUE_SERIAL);
    ProbeDefaults *defaults = ProbeDefaults.standardUserDefaults;
    static const enum cloud_notice_kind kinds[] = { CLOUD_NOTICE_ACCOUNT_CHANGED, CLOUD_NOTICE_CLOUD_DELETED };
    for (int i = 0; i < 2; i++) for (int way = 0; way < 4; way++) {
        begin();
        notices = 1; waiting_notice.kind = kinds[i];
        box_works = way != 3; box_presses = way == 2 ? -1 : way;   /* 0 and 1 the buttons, 2 dismissed, 3 not shown */
        host_cloud_saves_before_game();
        dispatch_sync(cloud_queue, ^{});
        assert(boxes == 1 && !notices && cloud_game_started);
        if (way >= 2)
            assert(!answers && !passes && done == 1 && ![defaults objectForKey:@"cloud_saves"]);
        else
            assert(answers == 1 && answered == way && passes == way && !done);
        assert(host_cloud_saves_enabled() == (way != 0) && atomic_load(&cloud_active) == (way != 0));
        assert(way || [[defaults objectForKey:@"cloud_saves"] isEqual:@NO]);
    }
    /* the same for a save that differs between devices: the other copy is taken only when asked for */
    for (int pressed = -1; pressed < 2; pressed++) {
        begin();
        notices = 1; waiting_notice.kind = CLOUD_NOTICE_CONFLICT; box_works = 1; box_presses = pressed;
        host_cloud_saves_before_game();
        dispatch_sync(cloud_queue, ^{});
        assert(boxes == 1 && done == 1 && restores == (pressed == 1) && host_cloud_saves_enabled());
    }
} return 0; }
''')


@needs_foundation
def test_a_wait_for_a_write_that_ran_out_is_not_repeated_by_the_scan_behind_it(tmp_path):
    """An app that leaves scans twice, as it goes inactive and in the background, and the system gives it one allowance of
    time for both. A scan asked for later waits for whatever is being written then."""
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    source = PREAMBLE + r'''
#include <time.h>
#include "port/ios/host/host_save_writer.h"
#include "port/runtime/cloud_saves.h"
static uint64_t cloud_write_wait_gave_up;
static int waits, passes, ends, idle;
static dispatch_semaphore_t waiting, go_on;
/* fake: a write that goes on until the test has asked for the scans it wants in line */
int host_save_writer_wait(double seconds) {
    assert(seconds == HOST_SAVE_WRITER_LEAVING_SECONDS);
    waits++;
    dispatch_semaphore_signal(waiting);
    dispatch_semaphore_wait(go_on, DISPATCH_TIME_FOREVER);
    return idle;
}
/* fake: the pass itself, which is not the subject */
static void cloud_pass_paced(enum cloud_pass pass, int now) { assert(pass == CLOUD_PASS_RUNNING && now); passes++; }
''' + probe_source.function_in(host, "cloud_scan", "host_cloud_saves.m") + r'''
/* two scans, the second asked for while the first waits; how often a write was waited for */
static int leave(int ends_idle) {
    int before = waits;
    idle = ends_idle;
    cloud_scan(nil);
    dispatch_semaphore_wait(waiting, DISPATCH_TIME_FOREVER);
    cloud_scan(^{ ends++; });
    dispatch_semaphore_signal(go_on);
    dispatch_semaphore_signal(go_on);        /* for the second, if it waits */
    dispatch_sync(cloud_queue, ^{});
    int count = waits - before;
    while (!dispatch_semaphore_wait(go_on, DISPATCH_TIME_NOW)) { }
    while (!dispatch_semaphore_wait(waiting, DISPATCH_TIME_NOW)) { }
    return count;
}
int main(void) { @autoreleasepool {
    (void)cloud_active;
    cloud_queue = dispatch_queue_create("scan", DISPATCH_QUEUE_SERIAL);
    waiting = dispatch_semaphore_create(0);
    go_on = dispatch_semaphore_create(0);
    int ran_out = leave(0), later = leave(0), finished = leave(1);
    printf("%d %d %d %d %d", ran_out, later, finished, passes, ends);
} return 0; }
'''
    path = tmp_path / "scan.m"
    path.write_text(source)
    binary = tmp_path / "scan"
    cc.build([path], output=binary, apple=True, includes=[str(ROOT), str(ROOT / "port/runtime")],
             options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"], host_stubs=True)
    out = subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=PROBE_RUN_SECONDS).stdout
    # waits when the first ran out, when that happens again later, and when the first saw the write end; every scan
    # still made its pass, and the background task's end was called each time
    assert out == "1 1 2 6 3"
