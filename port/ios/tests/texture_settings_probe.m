/* The Settings app's texture sizes (the real host_texture_settings.m, with UIKit's application stood in for): as the
   app enters the background main must not wait while the cache folders are counted, the app must hold a background
   task until the sizes are written, and give every task back exactly once, even when the system's time runs out
   first. The class: work that grows with the player's data is not done on the main thread during a transition. */
#include "test_wait.h"
#import <Foundation/Foundation.h>
#include <pthread.h>
#include <stdatomic.h>
#include <string.h>
#include <unistd.h>

#define CHECK(condition) do { if (!(condition)) { fprintf(stderr, "FAIL: %s:%d: %s\n", __FILE__, __LINE__, #condition); exit(1); } } while (0)

typedef NSUInteger UIBackgroundTaskIdentifier;
static const UIBackgroundTaskIdentifier UIBackgroundTaskInvalid = 0;
static NSString *const UIApplicationWillEnterForegroundNotification = @"foreground";
static NSString *const UIApplicationDidEnterBackgroundNotification = @"background";
static NSMutableDictionary<NSNumber *, void (^)(void)> *tasks;
@interface UIApplication : NSObject
@property(class, readonly) UIApplication *sharedApplication;
@end
@implementation UIApplication
+ (UIApplication *)sharedApplication
{
	static UIApplication *application;

	if (!application) application = [UIApplication new];
	return application;
}
- (UIBackgroundTaskIdentifier)beginBackgroundTaskWithName:(NSString *)name expirationHandler:(void (^)(void))handler
{
	static UIBackgroundTaskIdentifier last;

	CHECK(pthread_main_np() && name && handler);
	tasks[@(++last)] = handler;
	return last;
}
- (void)endBackgroundTask:(UIBackgroundTaskIdentifier)task
{
	CHECK(tasks[@(task)]);   /* once each */
	[tasks removeObjectForKey:@(task)];
}
@end

#include "host_texture_settings.inc"

static atomic_int counting_held, counts, counted_on_main;
static atomic_ulong cache_bytes;
/* fake: a folder that takes as long to count as the probe says */
uint64_t texture_cache_size(const char *directory)
{
	uint64_t bytes = atomic_load(&cache_bytes);

	CHECK(directory);
	if (pthread_main_np())
		atomic_fetch_add(&counted_on_main, 1);
	else
		CHECK(TEST_WAIT_UNTIL(!atomic_load(&counting_held)));
	atomic_fetch_add(&counts, 1);
	return strstr(directory, "astc-cache") ? 0 : bytes;
}
/* fake: the cache folder under the probe's root */
void host_texture_cache_path(const char *root, char *text, size_t size) { snprintf(text, size, "%s/upscaled", root); }
/* fake: an upscaler part way */
void host_texture_upscale_status(char *text, size_t size) { snprintf(text, size, "3 of 9 ready"); }
/* fake: nothing asks for a delete here */
int host_texture_upscale_delete_cache(const char *directory) { (void)directory; return 0; }
/* fake: the switch is written nowhere */
int host_config_write_boolean(const char *name, int value) { (void)name; (void)value; return 1; }

static NSString *shown(NSString *key) { return [NSUserDefaults.standardUserDefaults stringForKey:key]; }
static void post(NSString *name) { [NSNotificationCenter.defaultCenter postNotificationName:name object:nil]; }

int main(void)
{
	@autoreleasepool
	{
		alarm(TEST_WAIT_WATCHDOG_SECONDS);
		tasks = [NSMutableDictionary dictionary];
		host_texture_settings_observe("/nowhere");
		CHECK(TEST_WAIT_PUMPING_UNTIL(tasks.count == 0 && atomic_load(&counts) == 2));
		CHECK([shown(@"upscaled_textures_size") isEqual:@"None"]);

		/* into the background with a folder that is slow to count: the notice is over before the count is, and
		   the app holds a task for it */
		atomic_store(&counting_held, 1);
		atomic_store(&cache_bytes, 5000000);
		post(UIApplicationDidEnterBackgroundNotification);
		CHECK(!atomic_load(&counted_on_main));
		CHECK(tasks.count == 1 && atomic_load(&counts) == 2);
		atomic_store(&counting_held, 0);
		CHECK(TEST_WAIT_PUMPING_UNTIL(tasks.count == 0));
		CHECK(atomic_load(&counts) == 4 && [shown(@"upscaled_textures_size") containsString:@"5"]);
		CHECK([shown(@"prepared_textures_size") isEqual:@"None"]);
		CHECK([shown(@"upscaled_textures_status") isEqual:@"3 of 9 ready"]);

		/* the system's time runs out during the count: the task goes back at once, and only once */
		atomic_store(&counting_held, 1);
		post(UIApplicationDidEnterBackgroundNotification);
		tasks.allValues.firstObject();
		CHECK(tasks.count == 0);
		/* back again before that count is done: the size counted last is the one shown */
		atomic_store(&cache_bytes, 7000000);
		post(UIApplicationWillEnterForegroundNotification);
		CHECK(tasks.count == 1);
		atomic_store(&counting_held, 0);
		CHECK(TEST_WAIT_PUMPING_UNTIL(tasks.count == 0 && atomic_load(&counts) == 8));
		CHECK([shown(@"upscaled_textures_size") containsString:@"7"] && !atomic_load(&counted_on_main));
		[NSUserDefaults.standardUserDefaults removePersistentDomainForName:NSProcessInfo.processInfo.processName];
		puts("PASS: texture sizes are counted off the main thread inside a background task that always ends once");
	}
	return 0;
}
