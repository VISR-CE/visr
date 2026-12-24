/* The Settings app's texture pane (Settings.bundle): the "Upscale textures" switch, the size of the upscaled
   textures, and a switch that deletes them, acted on at launch and whenever the app comes back to the foreground. */
#import <UIKit/UIKit.h>
#include "host_config.h"
#include "host_texture_settings.h"
#include "texture_cache.h"
#include "host_texture_upscale.h"

static NSString *cache_directory(const char *data_root)
{
	char path[1024];

	host_texture_cache_path(data_root, path, sizeof(path));
	return @(path);
}

static NSString *size_text(uint64_t size)
{
	return size ? [NSByteCountFormatter stringFromByteCount:(long long)size
		countStyle:NSByteCountFormatterCountStyleFile] : @"None";
}

/* the data root, where the prepared original textures (astc-cache) are */
static NSString *prepared_root;

/* publishes the cache's size for the Settings app to show. Counting looks at every file of two folders, which can
   be thousands, so it is done off the main thread, one count at a time so that the newest is written last; the main
   thread goes on into the background or back into the game. Only on main are the settings written, since their
   observers run where they are written. The count holds a background task of its own, or the app could be suspended
   before the size is there; if the system's time runs out first the count finishes when the app is back. */
static void publish_size(NSString *directory)
{
	static dispatch_queue_t counting;
	/* (the prepared original textures stay under the data root) */
	NSString *prepared = [prepared_root stringByAppendingPathComponent:@"astc-cache"];
	/* how far the on-device upscaler has got, or that this device's profile does not upscale */
	char text[64];
	__block UIBackgroundTaskIdentifier task;
	void (^end)(void) = ^{
		if (task != UIBackgroundTaskInvalid)
			[UIApplication.sharedApplication endBackgroundTask:task];
		task = UIBackgroundTaskInvalid;
	};

	if (!counting)
		counting = dispatch_queue_create("texture cache size",
			dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL, QOS_CLASS_UTILITY, 0));
	host_texture_upscale_status(text, sizeof(text));
	NSString *status = text[0] ? @(text) : @"Off";
	task = [UIApplication.sharedApplication beginBackgroundTaskWithName:@"texture cache size" expirationHandler:end];
	dispatch_async(counting, ^{
		uint64_t size = texture_cache_size(directory.fileSystemRepresentation);
		uint64_t prepared_size = texture_cache_size(prepared.fileSystemRepresentation);

		dispatch_async(dispatch_get_main_queue(), ^{
			NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;

			[defaults setObject:size_text(size) forKey:@"upscaled_textures_size"];
			[defaults setObject:size_text(prepared_size) forKey:@"prepared_textures_size"];
			[defaults setObject:status forKey:@"upscaled_textures_status"];
			NSLog(@"texture cache: %llu bytes in %@", (unsigned long long)size, directory);
			end();
		});
	});
}

/* writes the switch into config.toml (the data folder is the working directory), where the game reads it at the
   next level load; only when the player changed it in Settings since the last write, so a hand edit of
   config.toml is not overwritten at every launch. A switch never changed from its default (on, as the game's)
   writes nothing: the first launch neither overwrites a hand edit nor writes config.toml before the game does */
static void apply_switch(NSUserDefaults *defaults)
{
	if (getenv("HALO_BENCHMARK_SUITE") && *getenv("HALO_BENCHMARK_SUITE"))
		return;   /* a benchmark suite leaves config.toml alone */
	BOOL wanted = [defaults boolForKey:@"upscaled_textures"];
	id applied = [defaults objectForKey:@"upscaled_textures_applied"];

	if (!applied && wanted)
		[defaults setBool:YES forKey:@"upscaled_textures_applied"];
	else if (!applied || [applied boolValue] != wanted)
	{
		if (host_config_write_boolean("display.upscaled_textures", wanted))
			[defaults setBool:wanted forKey:@"upscaled_textures_applied"];
		else
			NSLog(@"settings: could not write display.upscaled_textures to config.toml");
	}
}

void host_texture_settings_apply(const char *data_root)
{
	prepared_root = @(data_root);
	NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
	NSString *directory = cache_directory(data_root);

	[defaults registerDefaults:@{ @"upscaled_textures": @YES, @"delete_upscaled_textures": @NO,
		@"upscaled_textures_size": @"None", @"prepared_textures_size": @"None", @"upscaled_textures_status": @"Off" }];
	apply_switch(defaults);
	if ([defaults boolForKey:@"delete_upscaled_textures"])
	{
		if (host_texture_upscale_delete_cache(directory.fileSystemRepresentation))
			NSLog(@"texture cache: could not delete everything in %@", directory);
		[defaults setBool:NO forKey:@"delete_upscaled_textures"];
	}
	publish_size(directory);
}

void host_texture_settings_observe(const char *data_root)
{
	NSString *root = @(data_root);

	host_texture_settings_apply(data_root);
	[NSNotificationCenter.defaultCenter addObserverForName:UIApplicationWillEnterForegroundNotification object:nil
		queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
			(void)note;
			host_texture_settings_apply(root.fileSystemRepresentation);
		}];
	/* the player opens Settings by backgrounding the app, so the size shown must be current as the app leaves;
	   only the size: the delete waits for launch or the foreground */
	[NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidEnterBackgroundNotification object:nil
		queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
			(void)note;
			publish_size(cache_directory(root.fileSystemRepresentation));
		}];
}
