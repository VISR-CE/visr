/* tvOS: the player's settings, profiles and game types kept in NSUserDefaults (defaults_backup.h), because the data
   folder is in Caches and the system empties it when it needs room. At launch the files it removed come back; while
   the app runs, the archive is brought up to date every minute, whenever the app leaves the screen, and as soon as a
   profile or a game type is deleted or renamed. */
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include "host.h"
#include "defaults_backup.h"

static NSString *const backup_key = @"visr.backup";
static const int backup_seconds = 60;

static char backup_root[1024];
static atomic_int backup_enabled;
static dispatch_queue_t backup_queue;
static dispatch_source_t backup_timer;

static int backup_get(void *context, unsigned char **data, size_t *size) {
    (void)context;
    NSData *stored = [NSUserDefaults.standardUserDefaults dataForKey:backup_key];
    if (!stored.length) return 0;
    unsigned char *copy = malloc(stored.length);
    if (!copy) return 0;
    memcpy(copy, stored.bytes, stored.length);
    *data = copy;
    *size = stored.length;
    return 1;
}

/* the bytes of the app's other defaults, which count toward the same limit */
static size_t other_defaults_size(void) {
    NSString *name = NSBundle.mainBundle.bundleIdentifier;
    if (!name) return 0;
    NSMutableDictionary *others = [[NSUserDefaults.standardUserDefaults persistentDomainForName:name] mutableCopy];
    if (!others) return 0;
    [others removeObjectForKey:backup_key];
    return [NSPropertyListSerialization dataWithPropertyList:others format:NSPropertyListBinaryFormat_v1_0 options:0
                                                      error:NULL].length;
}

/* tvOS ends an app whose defaults pass its limit, inside setObject:forKey: itself: the archive is built to the room
   there is, and a larger one is refused */
static size_t backup_room(void *context, size_t stored) {
    (void)context;
    return defaults_backup_room(other_defaults_size(), stored);
}

static int backup_set(void *context, const unsigned char *data, size_t size) {
    size_t room = backup_room(context, [NSUserDefaults.standardUserDefaults dataForKey:backup_key].length);
    if (size > room) {
        host_logf(HOST_LOG_WARN, "backup: not stored, the app's other defaults leave %zu bytes and the system ends the app past its limit",
            room);
        return -1;
    }
    [NSUserDefaults.standardUserDefaults setObject:[NSData dataWithBytes:data length:size] forKey:backup_key];
    return 0;
}

static void backup_log(void *context, const char *message) {
    (void)context;
    host_logf(HOST_LOG_INFO, "%s", message);
}

static const defaults_backup_store backup_store = {NULL, backup_get, backup_set, backup_log, backup_room};

static int backup_skipped(void) {
    /* a benchmark suite's saves and profile are scratch (host_main.m), never the player's */
    const char *suite = getenv("HALO_BENCHMARK_SUITE");
    return suite && *suite;
}

void host_defaults_backup_restore(const char *data_root) {
    if (backup_skipped() || !data_root || strlen(data_root) >= sizeof(backup_root)) return;
    strcpy(backup_root, data_root);
    defaults_backup_summary summary = {0};
    int status = defaults_backup_restore(backup_root, &backup_store, &summary);
    if (summary.files)
        host_logf(HOST_LOG_INFO, "backup: put back %d files the system removed", summary.files);
    /* A file that could not be put back stays missing, and an archive made now would drop it for good, so the
       archive is left as it is until the next launch. A damaged archive is replaced by a good one. */
    if (status != 0 && summary.failed > 0) {
        host_logf(HOST_LOG_WARN, "backup: not updated this run, so the next launch can try again");
        return;
    }
    atomic_store(&backup_enabled, 1);
}

/* On the caller's thread: the note is on the disk before the first file of the folder goes. */
void host_defaults_backup_removing(const char *folder) {
    if (backup_root[0] && defaults_backup_removing(backup_root, folder) != 0)
        host_logf(HOST_LOG_WARN, "backup: a removed folder could not be noted");
}

static void backup_pass(void) {
    if (!atomic_load(&backup_enabled)) return;
    defaults_backup_summary summary = {0};
    if (defaults_backup_save(backup_root, &backup_store, DEFAULTS_BACKUP_LIMIT, &summary) != 0)
        host_logf(HOST_LOG_WARN, "backup: the archive could not be stored");
    else if (summary.stored)
        host_logf(HOST_LOG_INFO, "backup: stored %d files, %zu bytes%s", summary.files, summary.bytes,
            summary.units_left_out ? " (some left out, over the budget)" : "");
}

void host_defaults_backup_start(void) {
    if (!atomic_load(&backup_enabled)) return;
    backup_queue = dispatch_queue_create("visr.defaults-backup", DISPATCH_QUEUE_SERIAL);
    dispatch_async(backup_queue, ^{ backup_pass(); });
    backup_timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, backup_queue);
    dispatch_source_set_timer(backup_timer, dispatch_time(DISPATCH_TIME_NOW, backup_seconds * NSEC_PER_SEC),
        backup_seconds * NSEC_PER_SEC, NSEC_PER_SEC);
    dispatch_source_set_event_handler(backup_timer, ^{ backup_pass(); });
    dispatch_resume(backup_timer);
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserverForName:UIApplicationWillResignActiveNotification object:nil queue:nil
        usingBlock:^(NSNotification *note) { (void)note; dispatch_async(backup_queue, ^{ backup_pass(); }); }];
    /* (the system may have emptied the folder meanwhile: its files go back before the game writes there again) */
    [center addObserverForName:UIApplicationWillEnterForegroundNotification object:nil queue:nil
        usingBlock:^(NSNotification *note) { (void)note; dispatch_async(backup_queue, ^{ backup_pass(); }); }];
    [center addObserverForName:UIApplicationDidEnterBackgroundNotification object:nil queue:nil
        usingBlock:^(NSNotification *note) {
            (void)note;
            __block UIBackgroundTaskIdentifier task = UIBackgroundTaskInvalid;
            void (^end)(void) = ^{
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (task != UIBackgroundTaskInvalid) [UIApplication.sharedApplication endBackgroundTask:task];
                    task = UIBackgroundTaskInvalid;
                });
            };
            task = [UIApplication.sharedApplication beginBackgroundTaskWithName:@"VISRDefaultsBackup" expirationHandler:end];
            dispatch_async(backup_queue, ^{ backup_pass(); end(); });
        }];
    [center addObserverForName:NSUserDefaultsSizeLimitExceededNotification object:nil queue:nil
        usingBlock:^(NSNotification *note) {
            (void)note;
            host_logf(HOST_LOG_WARN, "backup: the system says the app's defaults are over its size limit");
        }];
}

/* A profile or a game type was deleted or renamed, here or by iCloud (host_save_folder_removed): the archive drops the old folder
   now rather than at the timer. Until it has, the note made before the deletion keeps a launch from restoring the folder. */
void host_defaults_backup_soon(void) {
    if (!atomic_load(&backup_enabled) || !backup_queue) return;
    dispatch_async(backup_queue, ^{ backup_pass(); });
}

void host_defaults_backup_leaving(double seconds) {
    if (!atomic_load(&backup_enabled) || !backup_queue) return;
    dispatch_semaphore_t finished = dispatch_semaphore_create(0);
    dispatch_async(backup_queue, ^{
        backup_pass();
        dispatch_semaphore_signal(finished);
    });
    if (dispatch_semaphore_wait(finished, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC_PER_SEC))) != 0)
        host_logf(HOST_LOG_INFO, "backup: the last pass did not finish in %.1f s; the archive stays the one before it", seconds);
}
