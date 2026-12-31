#include "host_startup.h"
#include "host_app_version.h"
/* Cloud saves in the host (host_cloud_saves.h): when they run, the queue the sync rules run on,
   the wait before the game starts, what the player is told, and the Settings page's rows.

   Nothing here runs on the game's thread except host_cloud_saves_directory_removed, which appends
   one line to a journal when the game deletes a save. The rules (port/runtime/cloud_saves.c) are
   single-threaded: every call into the engine is made on cloud_queue. Local saves are replaced
   only between the engine's local_write_begin and local_write_end, which hold cloud_gate; once
   the game starts, begin answers no for the rest of the run. */
#import <Foundation/Foundation.h>
#if HALO_NATIVE_MAC
#import <AppKit/AppKit.h>
#else
#import <UIKit/UIKit.h>
#endif
#include <SDL3/SDL.h>
#include <pthread.h>
#include <stdatomic.h>
#include <sys/stat.h>
#include "host.h"
#include "host_cloud_saves.h"
#include "host_fixed_date.h"
#include "host_save_writer.h"
#include "cloud_saves.h"
#include "guest_image.h"
#include "../../linux/include/halo_port_limits.h"
#include "host_player_text.h"

#define CLOUD_SCAN_SECONDS 15
/* At launch the game waits for the launch pass (one account check and one record list, usually well under a
 * second and started early in launch, so mostly overlapped) only this long on a device that has saves. The pass
 * keeps running after that: it can still upload, but once the game starts it can no longer replace a local save
 * (cloud_write_begin), so a newer save from another device is taken at the next launch and nothing is lost.
 * A first launch never waits long on iCloud: a new device starts with local saves, and what iCloud holds is taken
 * at the next launch. The notices wait as long as an empty device does. */
#define CLOUD_WAIT_SECONDS 3           /* at launch, on a device that has saves */
#define CLOUD_WAIT_EMPTY_SECONDS 5     /* on one that has none: a new device, or a purged Apple TV */
#define CLOUD_ANSWER_SECONDS 20        /* for what a notice's button asks for */
#define CLOUD_REQUEST_SECONDS (24 * 60 * 60)   /* a Settings request that cannot run: outlasts a short sign-out, and the player still remembers asking */

static struct cloud_engine *cloud_engine;      /* set once at launch and used on cloud_queue; host_cloud_saves_directory_removed asks only whether it is there */
static dispatch_queue_t cloud_queue;
static dispatch_source_t cloud_timer;
static pthread_mutex_t cloud_gate = PTHREAD_MUTEX_INITIALIZER;
static int cloud_game_started;                 /* under cloud_gate */
static _Atomic int cloud_active, cloud_launch_done;
static int cloud_delete_only;                  /* iCloud saves are off: this run deletes them from iCloud as asked, and never syncs */
static char cloud_save_root[1024], cloud_state_path[1100];

static long long cloud_now(void *context) { (void)context; return (long long)time(NULL); }
static void cloud_log(void *context, const char *line) { (void)context; host_logf(HOST_LOG_INFO, "cloud saves: %s", line); }
static void cloud_random(void *context, uint8_t *bytes, size_t size) { (void)context; arc4random_buf(bytes, size); }

static int cloud_write_begin(void *context) {
    (void)context;
    pthread_mutex_lock(&cloud_gate);
    if (!cloud_game_started && atomic_load(&cloud_active) && host_cloud_saves_enabled()) return 1;
    pthread_mutex_unlock(&cloud_gate);
    return 0;
}

/* every place the engine writes or removes a slot ends here, so this is where a removed folder is told */
static void cloud_write_end(void *context) {
    (void)context;
    pthread_mutex_unlock(&cloud_gate);
    host_save_folder_removed();
}

static void cloud_slot_removing(void *context, const char *folder) {
    (void)context;
    host_save_folder_removing(folder);
}

/* the Settings page's status line, and beside it whether that line says the saves are off: the text is for the player
and is never read back to decide anything */
static void cloud_publish(NSString *status) {
    BOOL off = !host_cloud_saves_enabled();
    [NSUserDefaults.standardUserDefaults setObject:off ? host_player_text(_text_cloud_saves_off) : status
        forKey:@"cloud_saves_status"];
    [NSUserDefaults.standardUserDefaults setBool:off forKey:@"cloud_saves_status_off"];
}

static void cloud_publish_waiting(void) { cloud_publish(host_player_text(_text_cloud_saves_waiting)); }

static void cloud_publish_state(enum cloud_state state) {
    if (!atomic_load(&cloud_active)) return;
    /* The menus draw this line with the disc's fonts, which have no letter for a region's own digits or AM and PM
       words, nor for the narrow space the system's short style puts before them: the time is in a fixed form, on the player's
       12- or 24-hour clock. */
    NSString *time = [host_fixed_date_formatter(host_fixed_time_format(NSLocale.currentLocale), nil)
        stringFromDate:NSDate.date];
    int slots = cloud_engine_synced_slots(cloud_engine);
    switch (state) {
    case CLOUD_STATE_IDLE:
        cloud_publish(host_player_text_filled(slots == 1 ? _text_cloud_saves_up_to_date_one : _text_cloud_saves_up_to_date_many,
            PLAYER_TEXT_NUMBER("count", slots), PLAYER_TEXT_STRING("time", time.UTF8String)));
        break;
    case CLOUD_STATE_PENDING: cloud_publish_waiting(); break;
    case CLOUD_STATE_NO_ACCOUNT: cloud_publish(host_player_text(_text_cloud_saves_no_account)); break;
    case CLOUD_STATE_QUOTA: cloud_publish(host_player_text(_text_cloud_saves_full)); break;
    case CLOUD_STATE_ACCOUNT_CHANGED: cloud_publish(host_player_text(_text_cloud_saves_other_account)); break;
    case CLOUD_STATE_CLOUD_DELETED: cloud_publish(host_player_text(_text_cloud_saves_deleted)); break;
    case CLOUD_STATE_NEWER_FORMAT: cloud_publish(host_player_text(_text_cloud_saves_newer)); break;
    case CLOUD_STATE_FAILED: cloud_publish(host_player_text(_text_cloud_saves_unavailable)); break;
    }
}

static void cloud_stop(void) {
    atomic_store(&cloud_active, 0);
    if (cloud_timer) dispatch_source_cancel(cloud_timer);
    cloud_timer = nil;
}

int host_cloud_saves_enabled(void) {
    /* On unless the player turned it off: a stored NO is the only way to be off. */
    id value = [NSUserDefaults.standardUserDefaults objectForKey:@"cloud_saves"];
    return value ? [value boolValue] : CLOUD_SAVES_DEFAULT_ON;
}

int host_cloud_saves_sync_allowed(void) {
    if (!host_cloud_saves_enabled()) {
        /* A Settings-app change must also latch this run off before a later reenable. */
        if (atomic_exchange(&cloud_active, 0)) {
            cloud_publish(host_player_text(_text_cloud_saves_off));
            if (cloud_queue) dispatch_async(cloud_queue, ^{ cloud_stop(); });
        }
        return 0;
    }
    return atomic_load(&cloud_active);
}

void host_cloud_saves_set_enabled(int enabled) {
    [NSUserDefaults.standardUserDefaults setBool:enabled != 0 forKey:@"cloud_saves"];
    if (!enabled) {
        /* Close the gate before returning to the guest; queued passes must see the change. */
        atomic_store(&cloud_active, 0);
        cloud_publish(host_player_text(_text_cloud_saves_off));
        if (cloud_queue) dispatch_async(cloud_queue, ^{ cloud_stop(); });
    } else if (!atomic_load(&cloud_active)) {
        cloud_publish(host_player_text(_text_cloud_saves_next_launch));
    }
}

const char *host_cloud_saves_status(void) {
    static _Thread_local char status[512];
    NSString *value = host_cloud_saves_enabled() ?
        [NSUserDefaults.standardUserDefaults stringForKey:@"cloud_saves_status"] : host_player_text(_text_cloud_saves_off);
    if (host_cloud_saves_enabled() && !atomic_load(&cloud_active) &&
            (!value.length || [NSUserDefaults.standardUserDefaults boolForKey:@"cloud_saves_status_off"])) value = host_player_text(_text_cloud_saves_next_launch);
    snprintf(status, sizeof(status), "%s", (value ?: host_player_text(_text_cloud_saves_next_launch)).UTF8String);
    return status;
}

/* cloud_queue only: the local saves as of the last pass that left nothing to do, as of the last
   pass whatever it left, and when that was */
static struct cloud_pacing cloud_pacing;

static void cloud_pass_paced(enum cloud_pass pass, int leaving_the_screen) {
    if (!host_cloud_saves_sync_allowed()) return;
    struct cloud_local_signatures signatures;
    cloud_local_signatures(cloud_save_root, cloud_state_path, &signatures);
    /* While the game runs a pass only uploads, and each pass begins by asking iCloud what it holds:
       cloud_pacing_due (cloud_saves.h) says when there is something worth asking for. */
    if (pass == CLOUD_PASS_RUNNING &&
            !cloud_pacing_due(&cloud_pacing, &signatures, (long long)CFAbsoluteTimeGetCurrent(), leaving_the_screen))
        return;
    enum cloud_state state = cloud_engine_sync(cloud_engine, pass);
    cloud_pacing_passed(&cloud_pacing, &signatures, state, (long long)CFAbsoluteTimeGetCurrent());
    cloud_publish_state(state);
    if (state == CLOUD_STATE_FAILED) {
        host_logf(HOST_LOG_WARN, "cloud saves: stopped for this run");
        cloud_stop();
    }
}

static void cloud_pass(enum cloud_pass pass) { cloud_pass_paced(pass, 0); }

/* Whether this signature carries the container. An app that asks CloudKit for a container its
   signature lacks is ended by an exception, and a sideloading tool that re-signs an unsigned build
   drops the entitlement, so the profile is read first. 1 yes, 0 no, -1 no profile to read. */
static int cloud_profile_has_container(NSString *container) {
    NSString *path = [NSBundle.mainBundle pathForResource:@"embedded" ofType:@"mobileprovision"];
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
    if (!path) path = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"Contents/embedded.provisionprofile"];
#endif
    NSData *profile = path ? [NSData dataWithContentsOfFile:path] : nil;
    if (!profile) return -1;
    /* a signed envelope around a property list */
    NSRange start = [profile rangeOfData:[@"<?xml" dataUsingEncoding:NSASCIIStringEncoding] options:0
        range:NSMakeRange(0, profile.length)];
    if (start.location == NSNotFound) return 0;
    NSRange end = [profile rangeOfData:[@"</plist>" dataUsingEncoding:NSASCIIStringEncoding] options:0
        range:NSMakeRange(start.location, profile.length - start.location)];
    if (end.location == NSNotFound) return 0;
    NSDictionary *list = [NSPropertyListSerialization propertyListWithData:
        [profile subdataWithRange:NSMakeRange(start.location, NSMaxRange(end) - start.location)] options:0 format:NULL error:NULL];
    if (![list isKindOfClass:NSDictionary.class]) return 0;
    NSDictionary *entitlements = list[@"Entitlements"];
    NSArray *containers = [entitlements isKindOfClass:NSDictionary.class] ?
        entitlements[@"com.apple.developer.icloud-container-identifiers"] : nil;
    NSArray *services = [entitlements isKindOfClass:NSDictionary.class] ? entitlements[@"com.apple.developer.icloud-services"] : nil;
    if (![containers isKindOfClass:NSArray.class] || ![containers containsObject:container]) return 0;
    /* (a profile may say "*" for the services) */
    return [services isKindOfClass:NSArray.class] ? [services containsObject:@"CloudKit"] :
        [(id)services isKindOfClass:NSString.class];
}

/* What the player can ask for in the Settings app, in the order a launch looks at it. A request that cannot run yet
   stays on for the next launch, with a note of when the app first saw it and for which iCloud account. */
static NSArray<NSString *> *cloud_request_kinds(void) { return @[@"cloud_saves_delete", @"cloud_saves_restore"]; }
static NSString *cloud_request_seen_key(NSString *kind) { return [kind stringByAppendingString:@"_seen"]; }

/* The request is carried out (dropped NULL) or dropped, with the reason for the log. */
static void cloud_request_over(NSString *kind, const char *dropped) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    [defaults setBool:NO forKey:kind];
    [defaults removeObjectForKey:cloud_request_seen_key(kind)];
    if (dropped) host_logf(HOST_LOG_WARN, "cloud saves: the request %s is dropped: %s", kind.UTF8String, dropped);
}

/* Drops a request this run cannot carry out, rather than leaving it to run on a later day against saves made since. A
   build that cannot use iCloud drops both. With iCloud saves off a restore is dropped, and a delete still runs: it syncs
   nothing. A run that finds no account keeps a request for CLOUD_REQUEST_SECONDS (cloud_requests_seen): being signed out
   can be brief, and the player would have to know to ask again. */
static void cloud_request_dropped(NSString *kind) {
    cloud_request_over(kind, [NSUserDefaults.standardUserDefaults boolForKey:kind] ? "this run does not sync" : NULL);
}
static void cloud_requests_dropped(void) {
    for (NSString *kind in cloud_request_kinds()) cloud_request_dropped(kind);
}

/* Before a launch acts on any request: notes the time of a new one and drops one that is too old. The Settings app does
   not say when a switch was turned on, so the first launch that sees it is the earliest time known. A time in the future
   means the clock was moved back since; the request's age is unknown then, and is counted from now. */
static void cloud_requests_seen(void) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    long long now = cloud_now(NULL);
    for (NSString *kind in cloud_request_kinds()) {
        NSDictionary *seen = [defaults dictionaryForKey:cloud_request_seen_key(kind)];
        long long first = [seen[@"time"] longLongValue];
        if (![defaults boolForKey:kind]) cloud_request_over(kind, NULL);   /* taken back: the next is a new one */
        else if (!seen || first > now)
            [defaults setObject:@{@"time": @(now), @"account": seen[@"account"] ?: @""} forKey:cloud_request_seen_key(kind)];
        else if (now - first > CLOUD_REQUEST_SECONDS) cloud_request_over(kind, "it is more than a day old");
    }
}

/* Whether a request runs at this launch. One that already waited runs only for the account it was made for, and waits on
   while nobody can say which account that is; a new one is not asked about. */
enum cloud_request_turn { CLOUD_REQUEST_NONE, CLOUD_REQUEST_RUN, CLOUD_REQUEST_WAIT };
static enum cloud_request_turn cloud_request_turn(NSString *kind) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    NSString *account = [defaults dictionaryForKey:cloud_request_seen_key(kind)][@"account"];
    char hash[CLOUD_HASH_SIZE];
    if (![defaults boolForKey:kind]) return CLOUD_REQUEST_NONE;
    if (!account.length) return CLOUD_REQUEST_RUN;
    if (cloud_engine_account(cloud_engine, hash) != CLOUD_OK) return CLOUD_REQUEST_WAIT;
    if ([account isEqualToString:@(hash)]) return CLOUD_REQUEST_RUN;
    cloud_request_over(kind, "it was made for another iCloud account");
    return CLOUD_REQUEST_NONE;
}

/* After the launch's work, for each request that is still on: the account it is for, as far as this device knows. */
static void cloud_requests_note_account(void) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    for (NSString *kind in cloud_request_kinds()) {
        NSDictionary *seen = [defaults dictionaryForKey:cloud_request_seen_key(kind)];
        char hash[CLOUD_HASH_SIZE];
        if (![defaults boolForKey:kind] || !seen || [seen[@"account"] length]) continue;
        cloud_engine_account(cloud_engine, hash);
        [defaults setObject:@{@"time": seen[@"time"], @"account": @(hash)} forKey:cloud_request_seen_key(kind)];
    }
}

/* The Settings page's "Delete saves from iCloud": the cloud's copy goes, this device's saves stay, and the setting
   goes off so that nothing is uploaded again unasked. The request stands until all of that is done: when iCloud cannot be
   reached, or the app ends in between, the next launch asks again, and this run uploads nothing the player asked to be
   rid of. */
static void cloud_delete_requested(enum cloud_request_turn turn) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    if (turn == CLOUD_REQUEST_RUN && cloud_engine_delete_cloud(cloud_engine) == CLOUD_OK) {
        /* A run that does not sync has the setting on only when the player turned it on since: that choice stands, for
           the next launch. */
        if (atomic_load(&cloud_active)) [defaults setBool:NO forKey:@"cloud_saves"];
        cloud_request_over(@"cloud_saves_delete", NULL);
        cloud_publish(host_player_text(_text_cloud_saves_next_launch));   /* "Off" when the setting is off */
    } else {
        cloud_publish_waiting();
        host_logf(HOST_LOG_WARN, "cloud saves: could not delete the saves from iCloud now; the next launch tries again");
    }
    cloud_stop();
}

/* The Settings page's "Restore the last set-aside save". The request is taken back before the restore, because one that
   went through and is made again swaps the save back. It stands for the next launch when iCloud could not be reached:
   nothing on this device or in the cloud's current saves has changed then. */
static void cloud_restore_requested(enum cloud_request_turn turn) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    [defaults setBool:NO forKey:@"cloud_saves_restore"];
    enum cloud_status status = turn == CLOUD_REQUEST_RUN ? cloud_engine_restore_copy(cloud_engine, NULL) : CLOUD_RETRY;
    if (status == CLOUD_RETRY || status == CLOUD_NO_ACCOUNT) {
        [defaults setBool:YES forKey:@"cloud_saves_restore"];
        host_logf(HOST_LOG_WARN, "cloud saves: could not restore the set-aside save now; the next launch tries again");
        return;
    }
    cloud_request_over(@"cloud_saves_restore", NULL);
    if (status != CLOUD_OK)
        host_logf(HOST_LOG_WARN, "cloud saves: there was no set-aside save to restore, or it could not be read");
}

/* The launch's work on cloud_queue: what the player asked for in Settings, then the pass that may write local saves. */
static void cloud_launch(void) {
    /* (off and on again since the start leaves this run without sync too) */
    int syncs = host_cloud_saves_enabled() && atomic_load(&cloud_active);
    if (!syncs) cloud_request_dropped(@"cloud_saves_restore");
    cloud_requests_seen();
    enum cloud_request_turn turn = cloud_request_turn(@"cloud_saves_delete");
    if (turn != CLOUD_REQUEST_NONE)
        cloud_delete_requested(turn);
    else if (syncs) {
        turn = cloud_request_turn(@"cloud_saves_restore");
        if (turn != CLOUD_REQUEST_NONE) cloud_restore_requested(turn);
        cloud_pass(CLOUD_PASS_LAUNCH);
    }
    atomic_store(&cloud_launch_done, 1);
    cloud_requests_note_account();   /* may ask iCloud, so the game does not wait for it */
}

void host_cloud_saves_start(const char *data_root, const char *save_root) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    NSDictionary<NSString *, NSString *> *environment = NSProcessInfo.processInfo.environment;
    [defaults registerDefaults:@{ @"cloud_saves": @(CLOUD_SAVES_DEFAULT_ON), @"cloud_saves_restore": @NO, @"cloud_saves_delete": @NO,
        @"cloud_saves_status": host_player_text(_text_cloud_saves_next_launch) }];
    /* a test run (tools/mac_run.py) plays with a data folder of its own and must not reach an account */
    if (environment[@"HALO_RUNNER"] || [environment[@"HALO_BENCHMARK_SUITE"] length] || [environment[@"HALO_CLOUD_SAVES"] isEqualToString:@"0"]) {
        host_logf(HOST_LOG_INFO, "cloud saves: off for this run");
        return;
    }
    /* known to every other run, for host_cloud_saves_directory_removed; naming them starts nothing */
    NSString *folder = [@(data_root) stringByAppendingPathComponent:@"cloud-saves"];
    snprintf(cloud_save_root, sizeof(cloud_save_root), "%s", save_root);
    snprintf(cloud_state_path, sizeof(cloud_state_path), "%s/state", folder.fileSystemRepresentation);
    int syncs = host_cloud_saves_enabled();
    if (!syncs) {
        cloud_request_dropped(@"cloud_saves_restore");
        cloud_publish(host_player_text(_text_cloud_saves_off));
        host_logf(HOST_LOG_INFO, "cloud saves: off in Settings");
        if (![defaults boolForKey:@"cloud_saves_delete"]) return;
    }
    int in_profile = cloud_profile_has_container(@HALO_CLOUD_CONTAINER);
#if TARGET_OS_SIMULATOR
    /* a simulator build has no profile; it may use the Mac's account when asked to */
    if (in_profile < 0 && [environment[@"HALO_CLOUD_SAVES"] isEqualToString:@"1"]) in_profile = 1;
#endif
    if (in_profile <= 0) {
        cloud_requests_dropped();
        cloud_publish(host_player_text(_text_cloud_saves_unavailable));
        host_logf(HOST_LOG_INFO, "cloud saves: off, this app's signature does not carry the iCloud container %s",
            HALO_CLOUD_CONTAINER);
        return;
    }
    struct cloud_store store;
    if (!host_cloudkit_store(HALO_CLOUD_CONTAINER, &store)) {
        cloud_requests_dropped();
        cloud_publish(host_player_text(_text_cloud_saves_unavailable));
        return;
    }
    cloud_delete_only = !syncs;
    /* the bookkeeping, in a folder of its own that device backups leave out: a device restored
       from another's backup must not take over what that one knew of the cloud */
    [NSFileManager.defaultManager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:nil];
    [[NSURL fileURLWithPath:folder] setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:nil];
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
    NSString *device = @"Mac";
    const char *platform = "macOS";
#else
    NSString *device = @(host_startup_get()->device_model);
    const char *platform = TARGET_OS_TV ? "tvOS" : TARGET_OS_VISION ? "visionOS" : "iOS";
#endif
    NSString *app = [NSString stringWithFormat:@"%@ (%@)",
        host_app_version_description(),
        [NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleVersion"]];
    struct cloud_config config = {
        .save_root = cloud_save_root, .state_path = cloud_state_path, .device = device.UTF8String,
        .platform = platform,
        .app = app.UTF8String, .image = HALO_GUEST_SHA256, .state_size = HALO_PORT_GAME_STATE_SIZE,
        .saved_game_version = HALO_PORT_SAVED_GAME_VERSION,
        .network_version = HALO_PORT_NETWORK_VERSION, .now = cloud_now, .log = cloud_log,
        .local_write_begin = cloud_write_begin, .local_write_end = cloud_write_end,
        .local_slot_removing = cloud_slot_removing, .random = cloud_random,
    };
    cloud_engine = cloud_engine_create(&config, &store);
    if (!cloud_engine) return;
    cloud_queue = dispatch_queue_create("visr.cloud-saves",
        dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL, QOS_CLASS_USER_INITIATED, 0));
    if (syncs) {
        atomic_store(&cloud_active, 1);
        cloud_publish(host_player_text(_text_cloud_saves_checking));
        host_logf(HOST_LOG_INFO, "cloud saves: on, container %s", HALO_CLOUD_CONTAINER);
    } else
        host_logf(HOST_LOG_INFO, "cloud saves: only deleting the saves in iCloud, as asked, container %s", HALO_CLOUD_CONTAINER);
    dispatch_async(cloud_queue, ^{ cloud_launch(); });
}

/* runs block on cloud_queue and waits for it up to seconds, the main run loop running meanwhile
   (a blocked main thread at launch is what the system's watchdog ends an app for); NO on a timeout */
static BOOL cloud_wait(double seconds, void (^block)(void)) {
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    if (block) dispatch_async(cloud_queue, ^{ block(); dispatch_semaphore_signal(done); });
    /* A launch pass is already ahead of this marker on the serial cloud queue. */
    if (!NSThread.isMainThread && !block)
        dispatch_async(cloud_queue, ^{ dispatch_semaphore_signal(done); });
    CFAbsoluteTime deadline = CFAbsoluteTimeGetCurrent() + seconds;
    if (!NSThread.isMainThread) {
        while (block ? dispatch_semaphore_wait(done, DISPATCH_TIME_NOW) != 0 : !atomic_load(&cloud_launch_done)) {
            if (!atomic_load(&cloud_active) || !host_cloud_saves_enabled() || CFAbsoluteTimeGetCurrent() >= deadline) return NO;
            double remaining = MIN(0.05, MAX(0, deadline - CFAbsoluteTimeGetCurrent()));
            if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(remaining * NSEC_PER_SEC))) == 0)
                return YES;
        }
        return YES;
    }
    while (block ? dispatch_semaphore_wait(done, DISPATCH_TIME_NOW) != 0 : !atomic_load(&cloud_launch_done)) {
        if (!atomic_load(&cloud_active) || !host_cloud_saves_enabled() || CFAbsoluteTimeGetCurrent() >= deadline) return NO;
        @autoreleasepool { CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.05, true); }
    }
    return YES;
}

/* gpu_metal.m: out of the frame workgroup until the next shown frame (ios_host.h) */
void gpu_metal_frame_deadline_leave(void);

/* a message with one or two buttons; returns the button's index */
/* an unanswered question is not a choice: only a pressed button 0 turns saves off */
static int cloud_answer_turns_off(int answer) {
    return answer == 0;
}

/* a lone OK dismisses with Return or Escape; with two buttons neither key defaults to one, so a dismissal reports no
   button (SDL gives -1) and only a pressed button counts as an answer */
static int cloud_default_flags(int has_second) {
    return has_second ? 0 : (SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT | SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT);
}

static int cloud_answer_from_button(int pressed) {
    return pressed < 0 ? CLOUD_NO_ANSWER : pressed;
}

static int cloud_ask(NSString *message, const char *first, const char *second) {
    SDL_MessageBoxButtonData buttons[2] = {
        { cloud_default_flags(second != NULL), 0, first },
        { 0, 1, second } };
    SDL_MessageBoxData box = { SDL_MESSAGEBOX_INFORMATION, NULL, player_text(_text_cloud_saves_title), message.UTF8String, second ? 2 : 1,
        buttons, NULL };
    int pressed = -1;
    /* SDL's box runs UIKit's loop on the drawing thread, and UIKit raises from its own interval when an animation
       begins on a thread in the frame workgroup (the benchmark menu's ask(), #51) */
    gpu_metal_frame_deadline_leave();
    if (!SDL_ShowMessageBox(&box, &pressed)) {
        host_logf(HOST_LOG_WARN, "cloud saves: could not show a message: %s", SDL_GetError());
        return CLOUD_NO_ANSWER;
    }
    return cloud_answer_from_button(pressed);
}

static NSString *cloud_describe(const struct cloud_summary *summary, BOOL this_device, BOOL saved_game) {
    static const enum player_text_entry difficulties[] = { _text_common_easy, _text_common_normal, _text_common_heroic,
        _text_common_legendary };
    const char *who = this_device ? player_text(_text_cloud_saves_this_device) :
        summary->device[0] ? summary->device : player_text(_text_cloud_saves_another_device);
    if (!saved_game)
        return host_player_text_filled(summary->levels == 1 ? _text_cloud_saves_levels_one : _text_cloud_saves_levels_many,
            PLAYER_TEXT_STRING("device", who), PLAYER_TEXT_NUMBER("levels", summary->levels));
    const char *title = cloud_level_title(summary->checkpoint_map);
    return summary->difficulty >= 0 && summary->difficulty < 4 ?
        host_player_text_filled(_text_cloud_saves_checkpoint_difficulty, PLAYER_TEXT_STRING("device", who),
            PLAYER_TEXT_STRING("level", title), PLAYER_TEXT_STRING("difficulty", player_text(difficulties[summary->difficulty]))) :
        host_player_text_filled(_text_cloud_saves_checkpoint, PLAYER_TEXT_STRING("device", who),
            PLAYER_TEXT_STRING("level", title));
}

/* what the passes so far left for the player, before the game starts */
static void cloud_show_notices(void) {
    for (int shown = 0; shown < 8 && atomic_load(&cloud_active) && host_cloud_saves_enabled(); shown++) {
        __block struct cloud_notice notice;
        __block int have = 0;
        if (!cloud_wait(CLOUD_WAIT_EMPTY_SECONDS, ^{ have = cloud_engine_notice(cloud_engine, &notice); }) || !have ||
            !atomic_load(&cloud_active) || !host_cloud_saves_enabled()) return;
        const struct cloud_notice current = notice;
        switch (current.kind) {
        case CLOUD_NOTICE_CONFLICT: {
            BOOL saved_game = !strncmp(current.unit, "save-", 5);
            const char *name = current.kept.player[0] ? current.kept.player : NULL;
            NSString *kept = cloud_describe(&current.kept, current.kept_local, saved_game);
            NSString *aside = cloud_describe(&current.aside, !current.kept_local, saved_game);
            NSString *message = saved_game ?
                host_player_text_filled(_text_cloud_saves_conflict_checkpoint,
                    PLAYER_TEXT_STRING("profile", name ?: player_text(_text_cloud_saves_unnamed_profile)),
                    PLAYER_TEXT_STRING("kept", kept.UTF8String), PLAYER_TEXT_STRING("aside", aside.UTF8String)) :
                host_player_text_filled(_text_cloud_saves_conflict_save,
                    PLAYER_TEXT_STRING("save", name ?: player_text(_text_cloud_saves_unnamed_save)),
                    PLAYER_TEXT_STRING("kept", kept.UTF8String), PLAYER_TEXT_STRING("aside", aside.UTF8String));
            if (cloud_ask(message, player_text(_text_common_ok), player_text(_text_cloud_saves_use_other)) == 1) {
                __block enum cloud_status status = CLOUD_RETRY;
                if (!cloud_wait(CLOUD_ANSWER_SECONDS, ^{ status = cloud_engine_restore_copy(cloud_engine, current.unit); }) ||
                    status != CLOUD_OK)
                    cloud_ask(host_player_text(_text_cloud_saves_other_not_fetched), player_text(_text_common_ok), NULL);
            }
            break;
        }
        case CLOUD_NOTICE_QUOTA:
            cloud_ask(host_player_text(_text_cloud_saves_storage_full),
                player_text(_text_common_ok), NULL);
            break;
        case CLOUD_NOTICE_NEWER_FORMAT:
            cloud_ask(host_player_text(_text_cloud_saves_newer_left_alone), player_text(_text_common_ok), NULL);
            break;
        case CLOUD_NOTICE_ACCOUNT_CHANGED:
        case CLOUD_NOTICE_CLOUD_DELETED: {
            BOOL account = current.kind == CLOUD_NOTICE_ACCOUNT_CHANGED;
            int carry_on = account ?
                cloud_ask(host_player_text(_text_cloud_saves_account_changed),
                    player_text(_text_cloud_saves_account_keep_here), player_text(_text_cloud_saves_account_add)) :
                cloud_ask(host_player_text(_text_cloud_saves_cloud_deleted),
                    player_text(_text_cloud_saves_turn_off), player_text(_text_cloud_saves_upload_again));
            if (carry_on == CLOUD_NO_ANSWER)
                break;  /* no answer is not a choice: store nothing, just dismiss the notice below */
            cloud_wait(CLOUD_ANSWER_SECONDS, ^{
                cloud_engine_answer(cloud_engine, carry_on);
                if (!cloud_answer_turns_off(carry_on))
                    cloud_pass(CLOUD_PASS_LAUNCH);
                else {
                    [NSUserDefaults.standardUserDefaults setBool:NO forKey:@"cloud_saves"];
                    cloud_publish(host_player_text(_text_cloud_saves_off));
                    cloud_stop();
                }
            });
            /* (cloud_engine_answer dropped the notice) */
            continue;
        }
        case CLOUD_NOTICE_RESTORE_INCOMPLETE:
            break;
        }
        cloud_wait(CLOUD_WAIT_EMPTY_SECONDS, ^{ cloud_engine_notice_done(cloud_engine); });
    }
}

static uint64_t cloud_write_wait_gave_up; /* when, by CLOCK_MONOTONIC; cloud_queue only */

static void cloud_scan(void (^then)(void)) {
    uint64_t asked = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    dispatch_async(cloud_queue, ^{
        /* the app is leaving the screen or was asked to look now: a checkpoint being written to the saved
           game is waited for here, on this queue, never on the main thread (the game may still run). An app that
           leaves asks twice, as it goes inactive and in the background: when the first wait ran out with the second
           scan in line, that one has the same write to wait for and what is left of the background time to use. */
        if (asked >= cloud_write_wait_gave_up && !host_save_writer_wait(HOST_SAVE_WRITER_LEAVING_SECONDS))
            cloud_write_wait_gave_up = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        cloud_pass_paced(CLOUD_PASS_RUNNING, 1);
        if (then) then();
    });
}

void host_cloud_saves_before_game(void) {
    if (!host_cloud_saves_sync_allowed()) return;
    int seconds = cloud_local_slot_count(cloud_save_root) ? CLOUD_WAIT_SECONDS : CLOUD_WAIT_EMPTY_SECONDS;
    if (cloud_wait(seconds, nil))
        cloud_show_notices();
    else
        host_logf(HOST_LOG_WARN, "cloud saves: iCloud did not answer within %d s; the game starts with the saves on this "
            "device, and what iCloud holds is looked at again at the next launch", seconds);
    /* from here on only the game changes the local saves; a replace in progress finishes first */
    pthread_mutex_lock(&cloud_gate);
    cloud_game_started = 1;
    pthread_mutex_unlock(&cloud_gate);
    if (!atomic_load(&cloud_active)) return;
    cloud_timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, cloud_queue);
    dispatch_source_set_timer(cloud_timer, dispatch_time(DISPATCH_TIME_NOW, CLOUD_SCAN_SECONDS * NSEC_PER_SEC),
        CLOUD_SCAN_SECONDS * NSEC_PER_SEC, NSEC_PER_SEC);
    dispatch_source_set_event_handler(cloud_timer, ^{ cloud_pass(CLOUD_PASS_RUNNING); });
    dispatch_resume(cloud_timer);
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserverForName:NSUserDefaultsDidChangeNotification object:NSUserDefaults.standardUserDefaults queue:nil
        usingBlock:^(NSNotification *note) { (void)note; host_cloud_saves_sync_allowed(); }];
#if HALO_NATIVE_MAC
    [center addObserverForName:NSApplicationWillResignActiveNotification object:nil queue:nil
        usingBlock:^(NSNotification *note) { (void)note; if (atomic_load(&cloud_active)) cloud_scan(nil); }];
#else
    [center addObserverForName:UIApplicationWillResignActiveNotification object:nil queue:nil
        usingBlock:^(NSNotification *note) { (void)note; if (atomic_load(&cloud_active)) cloud_scan(nil); }];
    [center addObserverForName:UIApplicationDidEnterBackgroundNotification object:nil queue:nil
        usingBlock:^(NSNotification *note) {
            (void)note;
            if (!atomic_load(&cloud_active)) return;
            /* the upload gets what time the system gives an app that has left the screen */
            __block UIBackgroundTaskIdentifier task = UIBackgroundTaskInvalid;
            void (^end)(void) = ^{
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (task != UIBackgroundTaskInvalid) [UIApplication.sharedApplication endBackgroundTask:task];
                    task = UIBackgroundTaskInvalid;
                });
            };
            task = [UIApplication.sharedApplication beginBackgroundTaskWithName:@"VISRCloudSaves" expirationHandler:end];
            cloud_scan(end);
        }];
#endif
    /* the switch turned off in Settings while the app was away stops the uploads at once; turned on, it
       takes effect at the next launch, when the saves may be compared before the game runs */
#if HALO_NATIVE_MAC
    NSString *foreground = NSApplicationWillBecomeActiveNotification;
#else
    NSString *foreground = UIApplicationWillEnterForegroundNotification;
#endif
    [center addObserverForName:foreground object:nil queue:nil
        usingBlock:^(NSNotification *note) {
            (void)note;
            if (atomic_load(&cloud_active) && !host_cloud_saves_enabled()) {
                host_logf(HOST_LOG_INFO, "cloud saves: turned off in Settings");
                cloud_publish(host_player_text(_text_cloud_saves_off));
                atomic_store(&cloud_active, 0);
                dispatch_async(cloud_queue, ^{ cloud_stop(); });
            }
        }];
}

void host_cloud_saves_directory_removed(const char *path) {
    char slot[CLOUD_SLOT_ID_SIZE];
    if (!cloud_state_path[0] || !cloud_slot_of_path(cloud_save_root, path, slot)) return;
    /* A run that does not sync (saves off, no iCloud here, only deleting) notes it too once this device has synced: the
       state file still lists the profile, and the next run that syncs would restore it. Without a state file no profile
       here is known to the cloud. */
    int syncs = cloud_engine && !cloud_delete_only;
    if (!syncs && access(cloud_state_path, F_OK) != 0) return;
    /* written before the game goes on, so that a crash right after cannot turn the deletion into a
       missing save that is restored */
    cloud_note_local_delete(cloud_state_path, slot);
}

void host_cloud_saves_leaving(double seconds) {
    if (!host_cloud_saves_sync_allowed() || !cloud_queue) return;
    pthread_mutex_lock(&cloud_gate);
    int started = cloud_game_started;
    pthread_mutex_unlock(&cloud_gate);
    if (!started) return;
    /* the game has stopped (this is its thread, or the main thread ending the app), so its files are whole */
    dispatch_semaphore_t finished = dispatch_semaphore_create(0);
    dispatch_async(cloud_queue, ^{
        cloud_pass(CLOUD_PASS_LEAVING);
        dispatch_semaphore_signal(finished);
    });
    if (dispatch_semaphore_wait(finished, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC_PER_SEC))) != 0)
        host_logf(HOST_LOG_INFO, "cloud saves: the last upload did not finish in %.1f s; it is made at the next launch", seconds);
}
