/* The little of UIKit that host_lifecycle.m and host_main.m's scene lookup use, over real Foundation notifications and
timers, for lifecycle_scene_probe.m: the test puts it on the include path as UIKit/UIKit.h. */
#import <Foundation/Foundation.h>

typedef NS_ENUM(NSInteger, UISceneActivationState) { UISceneActivationStateUnattached = -1,
    UISceneActivationStateForegroundActive, UISceneActivationStateForegroundInactive, UISceneActivationStateBackground };
typedef NS_ENUM(NSInteger, UIApplicationState) { UIApplicationStateActive, UIApplicationStateInactive,
    UIApplicationStateBackground };
typedef NSUInteger UIBackgroundTaskIdentifier;
#define UIBackgroundTaskInvalid 0
static NSNotificationName const UISceneDidEnterBackgroundNotification = @"scene background";
static NSNotificationName const UISceneWillEnterForegroundNotification = @"scene foreground";
static NSNotificationName const UISceneDidActivateNotification = @"scene active";
static NSNotificationName const UISceneWillDeactivateNotification = @"scene inactive";
static NSNotificationName const UISceneDidDisconnectNotification = @"scene disconnected";
static NSNotificationName const UIApplicationDidBecomeActiveNotification = @"app active";
static NSNotificationName const UIApplicationDidEnterBackgroundNotification = @"app background";

@interface UISceneSession : NSObject
@property(copy) NSString *role;
@end
@interface UIScene : NSObject
@property UISceneActivationState activationState;
@property(strong) UISceneSession *session;
@property(strong) id delegate;
@end
@interface UIWindowScene : UIScene
@end
@interface UIApplication : NSObject
@property(class, readonly) UIApplication *sharedApplication;
@property(strong) NSSet<UIScene *> *connectedScenes;
@property(readonly) UIApplicationState applicationState;
@property(readonly) NSTimeInterval backgroundTimeRemaining;
- (UIBackgroundTaskIdentifier)beginBackgroundTaskWithName:(NSString *)name expirationHandler:(void (^)(void))handler;
- (void)endBackgroundTask:(UIBackgroundTaskIdentifier)task;
@end
@interface NSProcessInfo (LifecycleProbe)
@property(readonly) BOOL isiOSAppOnMac, isMacCatalystApp;
@end
