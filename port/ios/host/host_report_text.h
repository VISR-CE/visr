#ifndef HOST_REPORT_TEXT_H
#define HOST_REPORT_TEXT_H
#include <string.h>
/* The text a report that leaves the device may carry. A name the system hands over (an AirPlay receiver, a television)
   is one a person chose, so a report says what kind of display it was and never what it is called. Every display name in
   a report is one of these; text from anywhere else becomes "other" (tools/test_report_text.py). */
#define HOST_REPORT_DISPLAY_KINDS(X) X("built-in") X("HDMI") X("AirPlay") X("other")

static inline const char *host_report_display_kind(const char *text) {
#define HOST_REPORT_DISPLAY_KIND(kind) if (text && !strcmp(text, kind)) return kind;
    HOST_REPORT_DISPLAY_KINDS(HOST_REPORT_DISPLAY_KIND)
#undef HOST_REPORT_DISPLAY_KIND
    return "other";
}

#ifdef __OBJC__
#import <Foundation/Foundation.h>
/* whether a value is one the device profiles accept for this setting (port_profile_keys.h) */
static inline BOOL host_report_profile_text(NSString *name,NSString *value) {
    NSString *choices=nil;
#define PROFILE_BOOLEAN(key)
#define PROFILE_INTEGER(key, minimum, maximum)
#define PROFILE_REAL(key, minimum, maximum)
#define PROFILE_STRING(key, accepted) if([name isEqual:@key])choices=@accepted;
#define PROFILE_SCENE(key)
#define PROFILE_VARIABLE(key)
#define PROFILE_EXTERNAL(key)
#include "../../linux/src/port_profile_keys.h"
#undef PROFILE_BOOLEAN
#undef PROFILE_INTEGER
#undef PROFILE_REAL
#undef PROFILE_STRING
#undef PROFILE_SCENE
#undef PROFILE_VARIABLE
#undef PROFILE_EXTERNAL
    if(!choices || !value.length || value.length>80)return NO;
    for(NSString *choice in [choices componentsSeparatedByString:@"|"]){
        if(![choice isEqual:@"#"] && [value isEqual:choice])return YES;
        if([choice isEqual:@"#"] && [name isEqual:@"display.frame_rate"] && value.length<=4 &&
           [value rangeOfCharacterFromSet:[[NSCharacterSet characterSetWithCharactersInString:@"0123456789"] invertedSet]].location==NSNotFound &&
           value.integerValue>=30 && value.integerValue<=1000)return YES;
    }
    return NO;
}

/* the words of the settings a device profile cannot set; every other setting is a number, a size, or a list of them */
#define HOST_REPORT_SETTING_WORDS @"true|false|on|off|auto|enhanced|classic|hardcore|fullscreen|borderless|windowed|" \
    "native|original|head|screen|side_by_side|log|band|wide|passthrough|dark|extended|extended_all|clock|system|display|" \
    "none|all|allies|enemies|teams|score|preferred"

/* A setting's text as a report may carry it. The settings file is one a person writes, so a value is sent only when it is
   a word the setting takes or is made of numbers ("1920x1080", "16, 16, 16, 150"); any other text becomes "other". */
static inline NSString *host_report_setting_text(NSString *name, NSString *value) {
    if (!value.length || host_report_profile_text(name, value)) return value ?: @"";
    if ([[HOST_REPORT_SETTING_WORDS componentsSeparatedByString:@"|"] containsObject:value]) return value;
    NSString *numbers = @"^-?[0-9]+(\\.[0-9]+)?((x|, ?)-?[0-9]+(\\.[0-9]+)?)*$";
    if (value.length <= 80 && [value rangeOfString:numbers options:NSRegularExpressionSearch].length == value.length) return value;
    return @"other";
}

/* a graphics snapshot with every text value of its settings checked */
static inline NSDictionary *host_report_graphics(NSDictionary *snapshot) {
    NSMutableDictionary *checked = [snapshot mutableCopy], *values = [snapshot[@"values"] mutableCopy];
    for (NSString *name in [values allKeys])
        if ([values[name] isKindOfClass:NSString.class]) values[name] = host_report_setting_text(name, values[name]);
    checked[@"values"] = values;
    return checked;
}
#endif
#endif
