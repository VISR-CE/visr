/* Which of the app's scenes is the immersive space. Only its session's role tells (CPSceneSessionRoleImmersiveSpace-
Application on visionOS 26, UIKit's on others): every hosted scene's delegate is SwiftUI's own. */
#pragma once
#import <UIKit/UIKit.h>

static inline BOOL scene_is_space(UIScene *scene) {
    return [scene.session.role hasSuffix:@"ImmersiveSpaceApplication"];
}
