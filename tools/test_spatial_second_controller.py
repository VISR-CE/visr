"""A Sense controller passed over because its hand was taken is tracked once that hand is free.

Bug class: a refusal that outlives its reason. A second controller for a hand isn't tracked while the first is
connected, and nothing loaded it when the first went away: that hand stayed untracked until the player turned the
controller off and on.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc, source  # noqa: E402

SPATIAL = ROOT / 'port/ios/host/host_spatial.m'
METHODS = ('load:', 'loadAgain:', 'loaded:', 'disconnect:', 'publishOwnership')
PRELUDE = r'''
#import <Foundation/Foundation.h>
#include <stdio.h>
#define HOST_LOG_INFO 0
#define HOST_LOG_WARN 1
#define HOST_LOG_PRIVATE "%s"
enum { EVENT_LOADED };
typedef enum { ar_accessory_chirality_unspecified, ar_accessory_chirality_left, ar_accessory_chirality_right } chirality_t;
@protocol GCDevice
@end
@interface GCController : NSObject <GCDevice>
@property chirality_t side;
@end
@implementation GCController
@end
typedef GCController *ar_accessory_t;
typedef NSError *ar_error_t;
typedef NSArray *ar_strings_t;
@interface HostSpatialEvent : NSObject
@property int kind;
@property GCController *controller;
@property ar_accessory_t accessory;
@property NSString *text;
@end
@implementation HostSpatialEvent
@end
@interface HostSpatialController : NSObject
@property GCController *controller;
@property ar_accessory_t accessory;
@property id haptics;
@property int hand, loading, attempts;
@end
@implementation HostSpatialController
@end
static int owns_sense_controllers, refuse_loads;
/* fake: an accessory is its controller, and loads at once */
static void ar_accessory_load_from_device(GCController *controller,
	void (^done)(id<GCDevice>, bool, ar_error_t, ar_accessory_t))
{
	done(controller, !refuse_loads, nil, refuse_loads ? nil : controller);
}
static chirality_t ar_accessory_get_inherent_chirality(ar_accessory_t accessory) { return accessory.side; }
/* fake: no locations */
static ar_strings_t ar_accessory_copy_location_names(ar_accessory_t accessory) { return @[]; }
/* fake: none to list */
static void ar_strings_enumerate_strings(ar_strings_t names, bool (^each)(const char *)) { }
static const char *ar_accessory_get_name(ar_accessory_t accessory) { return "x"; }
static const char *controller_name(GCController *controller) { return "x"; }
static const char *hand_name(int hand) { return hand ? "right" : "left"; }
static NSString *error_text(NSError *error) { return @"refused"; }
/* fake: no log */
static void host_logf(int level, const char *format, ...) { }
/* fake: no log */
static void host_spatial_controls_log_names(GCController *controller, const char *hand) { }
/* fake: the controller stands for its own haptics */
static id host_spatial_haptics_start(GCController *controller, const char *hand) { return controller; }
static id rumble[2];
/* fake: records which hand has rumble, which the checks read */
static void host_spatial_rumble_attach(int hand, id haptics) { rumble[hand] = haptics; }
@interface HostSpatialTracker : NSObject
@end
@implementation HostSpatialTracker
{
	@public NSMutableArray<HostSpatialController *> *controllers;
	int dirty;
}
- (HostSpatialController *)entryFor:(GCController *)controller
{
	for (HostSpatialController *entry in controllers)
		if (entry.controller == controller)
			return entry;
	return nil;
}
/* fake: the real one queues the event for the next frame */
- (void)push:(HostSpatialEvent *)event { [self loaded:event]; }
'''
MAIN = r'''
@end
static GCController *add(HostSpatialTracker *tracker, chirality_t side)
{
	HostSpatialController *entry = [HostSpatialController new];
	entry.controller = [GCController new];
	entry.controller.side = side;
	entry.hand = -1;
	[tracker->controllers addObject:entry];
	[tracker load:entry];
	return entry.controller;
}
static int check(int ok, const char *what) { if (!ok) printf("FAILED: %s\n", what); return !ok; }
int main(void)
{
	@autoreleasepool
	{
		HostSpatialTracker *tracker = [HostSpatialTracker new];
		int bad = 0;

		tracker->controllers = [NSMutableArray array];
		add(tracker, ar_accessory_chirality_left);
		GCController *first = add(tracker, ar_accessory_chirality_right);
		bad |= check(owns_sense_controllers, "both hands are tracked");
		GCController *second = add(tracker, ar_accessory_chirality_right);
		bad |= check(![tracker entryFor:second].accessory, "a second right controller waits");
		[tracker disconnect:first];
		bad |= check([tracker entryFor:second].accessory && [tracker entryFor:second].hand == 1,
			"the second one takes the free hand");
		bad |= check(rumble[1] == second, "and its rumble");
		bad |= check(owns_sense_controllers, "both hands are tracked again");
		refuse_loads = 1;
		[tracker disconnect:second];
		GCController *broken = add(tracker, ar_accessory_chirality_right);
		int attempts = [tracker entryFor:broken].attempts;
		[tracker disconnect:add(tracker, ar_accessory_chirality_right)];
		bad |= check(attempts == 2 && [tracker entryFor:broken].attempts == 2,
			"one that held no hand leaving loads nothing");
		return bad;
	}
}
'''
needs_apple = pytest.mark.skipif(not cc.available(apple=True), reason='needs the Apple toolchain')


def _run(tmp_path, edit=None):
    text = '\n'.join(source.function(SPATIAL, name) for name in METHODS)
    if edit:
        assert edit[0] in text, edit[0]
        text = text.replace(*edit)
    path = tmp_path / 'second_controller.m'
    path.write_text(PRELUDE + text + MAIN)
    probe = tmp_path / 'second_controller'
    cc.build([path], output=probe, std='gnu11', relaxed=['unused-function', 'unused-parameter'],
             options=['-fobjc-arc', '-framework', 'Foundation'])
    return subprocess.run([str(probe)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


@needs_apple
def test_the_second_controller_takes_a_freed_hand(tmp_path):
    result = _run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@needs_apple
def test_the_probe_sees_the_old_behavior(tmp_path):
    result = _run(tmp_path, ('[self loadAgain:"a hand is free"];', ';'))
    assert 'FAILED: the second one takes the free hand' in result.stdout
