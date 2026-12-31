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
        "cloud_publish", "cloud_publish_waiting", "cloud_publish_state", "cloud_stop", "host_cloud_saves_enabled",
        "cloud_request_kinds", "cloud_request_seen_key", "cloud_request_over", "cloud_request_dropped",
        "cloud_requests_dropped", "host_cloud_saves_sync_allowed",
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
    /* iCloud saves off, by which requests stand: only a delete goes on to iCloud, and that run does not sync. A restore
       is not kept for the day they are turned on, and with nothing to delete the run has no business with iCloud */
    for (int asked = 0; asked < 4; asked++) {
        int deletes = !suppressed && (asked & 1);
        startup_calls = started_syncing = 0;
        [ProbeDefaults.standardUserDefaults setBool:(asked & 1) != 0 forKey:@"cloud_saves_delete"];
        [ProbeDefaults.standardUserDefaults setBool:(asked & 2) != 0 forKey:@"cloud_saves_restore"];
        host_cloud_saves_start("unused", "unused");
        assert(startup_calls == deletes && cloud_delete_only == deletes && !started_syncing);
        assert(!host_cloud_saves_enabled() && !atomic_load(&cloud_active) && !host_cloud_saves_sync_allowed());
        assert(request_stands(@"cloud_saves_delete") == (asked & 1));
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

    /* a request that outlives the launch it was made for: a build that cannot use iCloud drops one, and does not leave
       it for a later build that can; a test run touches nothing; a start that goes ahead leaves it to the launch's
       work, except a restore with iCloud saves off */
    for (int i = 0; i < 8; i++) {
        static const int profile[] = { -1, 0, 1, 1 }, store[] = { 1, 1, 0, 1 };
        int saves_on = i < 4;
        container_in_profile = profile[i % 4]; store_opens = store[i % 4]; startup_calls = started_syncing = 0; cloud_delete_only = 0;
        [ProbeDefaults.standardUserDefaults setBool:saves_on forKey:@"cloud_saves"];
        requests_make();
        host_cloud_saves_start("unused", "unused");
        int goes_on = i % 4 == 3;
        assert(request_stands(@"cloud_saves_delete") == (suppressed || goes_on));
        assert(request_stands(@"cloud_saves_restore") == (suppressed || (goes_on && saves_on)));
        assert(startup_calls == (!suppressed && goes_on) && host_cloud_saves_enabled() == saves_on);
        assert(cloud_delete_only == (!suppressed && goes_on && !saves_on));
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
        "cloud_publish", "host_cloud_saves_enabled", "cloud_request_kinds", "cloud_request_seen_key",
        "cloud_request_over", "cloud_request_dropped", "cloud_requests_dropped", "host_cloud_saves_directory_removed"])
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


def requests_source(main):
    """The launch's real work on the Settings requests, with the cloud, the clock and the account played by the test."""
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    limit = probe_source.macro_in(host, "CLOUD_REQUEST_SECONDS", "host_cloud_saves.m")
    functions = "\n".join(probe_source.function_in(host, name, "host_cloud_saves.m") for name in [
        "cloud_publish", "cloud_publish_waiting", "cloud_stop", "host_cloud_saves_enabled",
        "cloud_request_kinds", "cloud_request_seen_key", "cloud_request_over", "cloud_request_dropped",
        "cloud_requests_seen", "cloud_request_turn", "cloud_requests_note_account",
        "cloud_delete_requested", "cloud_restore_requested", "cloud_launch"])
    source = PREAMBLE + r'''
#include "port/runtime/cloud_saves.h"
#define HOST_LOG_WARN 1
#undef host_logf
#define host_logf(level, ...) ((void)(level), warnings++, snprintf(warned, sizeof(warned), __VA_ARGS__))
static int warnings;
static char warned[256];
static _Atomic int cloud_launch_done;
static struct cloud_engine *cloud_engine;
static enum cloud_status answer;
static int deletes, restores, passes, asked_during;
static int turned_on_during;                        /* the player turns saves on while the deletion runs */
static int accounts;                                /* times the account was asked for */
static const char *signed_in, *last_known = "";    /* signed_in NULL: signed out, or not known now */
static long long now = 1800000000;
static long long cloud_now(void *context) { (void)context; return now; }
enum cloud_status cloud_engine_account(struct cloud_engine *engine, char hash[CLOUD_HASH_SIZE]) {
    (void)engine; accounts++;
    snprintf(hash, CLOUD_HASH_SIZE, "%s", signed_in ? signed_in : last_known);
    return signed_in ? CLOUD_OK : CLOUD_NO_ACCOUNT;
}
static BOOL on(NSString *key) { return [NSUserDefaults.standardUserDefaults boolForKey:key]; }
enum cloud_status cloud_engine_delete_cloud(struct cloud_engine *engine) {
    (void)engine; deletes++; asked_during = on(@"cloud_saves_delete");
    if (turned_on_during) [NSUserDefaults.standardUserDefaults setBool:YES forKey:@"cloud_saves"];
    return answer;
}
enum cloud_status cloud_engine_restore_copy(struct cloud_engine *engine, const char *unit) {
    (void)engine; (void)unit; restores++; asked_during = on(@"cloud_saves_restore"); return answer;
}
static void cloud_pass(enum cloud_pass pass) { assert(pass == CLOUD_PASS_LAUNCH); passes++; }
'''
    turns = probe_source.enumeration_in(host, "CLOUD_REQUEST_WAIT", "host_cloud_saves.m")
    source += limit + "\n" + turns + "\n" + functions + r'''
static void launch_as(int active, enum cloud_status status) {
    answer = status; deletes = restores = passes = 0; accounts = warnings = 0; asked_during = -1;
    atomic_store(&cloud_active, active); atomic_store(&cloud_launch_done, 0);
    cloud_launch();
    assert(atomic_load(&cloud_launch_done));
}
static void launch(enum cloud_status status) { launch_as(1, status); }
'''
    return (source + main).replace("NSUserDefaults", "ProbeDefaults")


def run_requests(tmp_path, main):
    path = tmp_path / "requests.m"
    path.write_text(requests_source(main))
    binary = tmp_path / "requests"
    cc.build([path], output=binary, apple=True, includes=["."],
             options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"], host_stubs=True)
    subprocess.run([str(binary)], check=True)


@needs_foundation
def test_a_settings_request_stands_until_it_is_carried_out(tmp_path):
    """The Settings page's recovery rows are the player's requests. One that could not reach iCloud is asked again by
    the next launch, and one that ends with the app is not forgotten halfway. One found by a run that cannot carry it
    out at all is dropped: the class is a request that outlives the launch it was made for."""
    host = (ROOT / "port/ios/host/host_cloud_saves.m").read_text()
    start = probe_source.function_in(host, "host_cloud_saves_start", "host_cloud_saves.m")
    assert probe_source.calls_in_order(start, "cloud_launch()") and "setBool" not in start, "only the launch's work may take a request back"
    run_requests(tmp_path, r'''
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

    /* a run that does not sync, however it came to that: iCloud saves off since before the start, turned off before the
       launch's work, or turned off and on again before it. For every mix of requests: a delete is carried out and
       leaves the setting as the player last put it, a restore is dropped, no save goes up or down, and nothing is left
       for a later launch */
    static const struct { int saves, active; } without_sync[] = { { 0, 0 }, { 0, 1 }, { 1, 0 } };
    for (int i = 0; i < 3; i++) for (int asked = 0; asked < 4; asked++) {
        int asked_delete = asked & 1, saves = without_sync[i].saves;
        [defaults setBool:asked_delete forKey:@"cloud_saves_delete"];
        [defaults setBool:(asked & 2) != 0 forKey:@"cloud_saves_restore"];
        [defaults setBool:saves forKey:@"cloud_saves"];
        launch_as(without_sync[i].active, CLOUD_OK);
        assert(deletes == asked_delete && !restores && !passes && atomic_load(&cloud_launch_done));
        assert(!on(@"cloud_saves_delete") && !on(@"cloud_saves_restore"));
        assert(on(@"cloud_saves") == (saves && !(asked_delete && without_sync[i].active)));
        if (asked_delete) assert([[defaults stringForKey:@"cloud_saves_status"] isEqualToString:on(@"cloud_saves") ? @"Starts next launch" : @"Off"]);
        [defaults setBool:YES forKey:@"cloud_saves"];
        launch(CLOUD_OK);
        assert(!deletes && !restores && passes == 1 && on(@"cloud_saves"));
    }

    /* killed or refused halfway: the request stands, nothing is synced, and the next launch does it again */
    [defaults setBool:NO forKey:@"cloud_saves"];
    [defaults setBool:YES forKey:@"cloud_saves_delete"];
    for (int i = 0; i < 2; i++) {
        launch_as(0, failures[i]);
        assert(deletes == 1 && !passes && on(@"cloud_saves_delete") && !on(@"cloud_saves"));
    }
    launch_as(0, CLOUD_OK);
    assert(deletes == 1 && !passes && !on(@"cloud_saves_delete") && !on(@"cloud_saves"));

    /* turned on while that deletion is on its way: they stay on, whether it goes through or not, and start with the
       next launch that has nothing left to delete */
    turned_on_during = 1;
    for (int i = 0; i < 2; i++) {
        enum cloud_status status = i ? CLOUD_OK : CLOUD_RETRY;
        [defaults setBool:NO forKey:@"cloud_saves"];
        [defaults setBool:YES forKey:@"cloud_saves_delete"];
        launch_as(0, status);
        assert(deletes == 1 && !passes && on(@"cloud_saves") && on(@"cloud_saves_delete") == (status != CLOUD_OK));
    }
    turned_on_during = 0;
    launch(CLOUD_OK);
    assert(!deletes && passes == 1 && on(@"cloud_saves"));
} return 0; }
''')


@needs_foundation
def test_a_settings_request_does_not_outlive_its_day_or_its_account(tmp_path):
    """Every kind of stored request: one that cannot run yet is tried again for a day from the launch that first saw it,
    for the account it was seen with. After that, or for anybody else, it is dropped, its switch goes off and the log
    says so. The class is a stored request that runs in circumstances the player did not ask it for."""
    run_requests(tmp_path, r'''
#define A_DAY (24 * 60 * 60)
static NSString *kind;
static int syncs;   /* iCloud saves are on; off, only a delete has a day (a restore is dropped at once) */
static int runs(void) { return [kind hasSuffix:@"delete"] ? deletes : restores; }
static void ask(void) {   /* a new request */
    [NSUserDefaults.standardUserDefaults setBool:syncs forKey:@"cloud_saves"];
    [NSUserDefaults.standardUserDefaults setBool:YES forKey:kind];
}
static void take_back(void) { [NSUserDefaults.standardUserDefaults setBool:NO forKey:kind]; launch(CLOUD_OK); }
static void dropped(void) {
    assert(!deletes && !restores && passes == syncs && !on(kind) && on(@"cloud_saves") == syncs);
    assert(warnings == 1 && strstr(warned, kind.UTF8String) && strstr(warned, "dropped"));
    launch(CLOUD_OK);
    assert(!deletes && !restores && passes == syncs && !warnings);
}
int main(void) { @autoreleasepool {
    assert(cloud_request_kinds().count == 2);
    for (kind in cloud_request_kinds()) for (syncs = [kind hasSuffix:@"delete"] ? 0 : 1; syncs < 2; syncs++) {
        /* one that can run at once runs at once, with no question about the account, whoever synced last */
        signed_in = "anna"; last_known = "ben";
        ask(); launch(CLOUD_OK);
        assert(runs() == 1 && !on(kind) && !accounts && !warnings);

        /* within the day it is tried at every launch, and the last of them carries it out */
        signed_in = NULL; last_known = "anna";
        ask(); launch(CLOUD_NO_ACCOUNT);
        assert(runs() == 1 && on(kind));
        now += A_DAY / 2; launch(CLOUD_NO_ACCOUNT);
        assert(on(kind) && warnings == 1);
        now += A_DAY / 2; signed_in = "anna"; launch(CLOUD_OK);
        assert(runs() == 1 && !on(kind));

        /* the day is counted from the first launch that saw it, not from the latest */
        signed_in = NULL;
        ask(); launch(CLOUD_NO_ACCOUNT);
        now += A_DAY - 1; launch(CLOUD_NO_ACCOUNT);
        assert(on(kind));
        now += 2; signed_in = "anna"; launch(CLOUD_OK);
        dropped();

        /* somebody else signs in: the account was known from the last sync, or from the launch that saw the request */
        for (int seen = 0; seen < 2; seen++) {
            signed_in = seen ? "anna" : NULL; last_known = seen ? "ben" : "anna";
            ask(); launch(CLOUD_RETRY);
            assert(runs() == 1 && on(kind));
            now += 60; signed_in = "ben"; launch(CLOUD_OK);
            dropped();
        }

        /* while nobody can say who is signed in, a request that belongs to an account does not run */
        signed_in = NULL; last_known = "anna";
        ask(); launch(CLOUD_NO_ACCOUNT);
        now += 60; launch(CLOUD_OK);
        assert(!deletes && !restores && on(kind) && warnings == 1);
        take_back();

        /* a device that never synced has no account to hold it to; the first one seen is it */
        signed_in = NULL; last_known = "";
        ask(); launch(CLOUD_NO_ACCOUNT);
        now += 60; signed_in = "anna"; launch(CLOUD_RETRY);
        assert(runs() == 1 && on(kind));
        now += 60; signed_in = "ben"; launch(CLOUD_OK);
        dropped();

        /* a clock that moved back: the request is not dropped, and has a day from there, not until the old date */
        signed_in = NULL; last_known = "anna";
        ask(); launch(CLOUD_NO_ACCOUNT);
        now -= 400LL * A_DAY; launch(CLOUD_NO_ACCOUNT);
        assert(on(kind));
        now += A_DAY + 1; signed_in = "anna"; launch(CLOUD_OK);
        dropped();

        /* taken back, carried out or dropped by a run that does not sync, it is forgotten: the next is a new one */
        for (int end = 0; end < 3; end++) {
            signed_in = NULL; last_known = "anna";
            ask(); launch(CLOUD_NO_ACCOUNT);
            assert(on(kind));
            if (end == 0) take_back();
            else if (end == 1) { signed_in = "anna"; launch(CLOUD_OK); }
            else {   /* the switch went off too, so that run finds only the note */
                [NSUserDefaults.standardUserDefaults setBool:NO forKey:kind];
                [NSUserDefaults.standardUserDefaults setBool:NO forKey:@"cloud_saves"];
                launch(CLOUD_OK);
            }
            assert(!on(kind));
            now += 3 * A_DAY; signed_in = "ben";
            ask(); launch(CLOUD_OK);
            assert(runs() == 1 && !on(kind) && !warnings);
        }
    }

    /* both at once: the restore waits behind the deletion, and its day runs too */
    signed_in = NULL; last_known = "anna";
    syncs = 1; kind = @"cloud_saves_restore"; ask();
    kind = @"cloud_saves_delete"; ask();
    launch(CLOUD_NO_ACCOUNT);
    assert(deletes == 1 && !restores && on(@"cloud_saves_delete") && on(@"cloud_saves_restore"));
    now += A_DAY + 1; signed_in = "anna"; launch(CLOUD_OK);
    assert(!deletes && !restores && passes == 1 && warnings == 2);
    assert(!on(@"cloud_saves_delete") && !on(@"cloud_saves_restore"));
} return 0; }
''')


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
        "cloud_publish", "cloud_stop", "host_cloud_saves_enabled", "host_cloud_saves_sync_allowed", "cloud_wait",
        "cloud_answer_turns_off", "cloud_default_flags", "cloud_answer_from_button", "cloud_ask", "cloud_show_notices",
        "host_cloud_saves_before_game"])
    source = PREAMBLE + r'''
#define HALO_NATIVE_MAC 1
#import <AppKit/AppKit.h>
#include <pthread.h>
#include <unistd.h>
#include "port/runtime/cloud_saves.h"
#define HOST_LOG_WARN 1
static _Atomic int cloud_launch_done;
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
