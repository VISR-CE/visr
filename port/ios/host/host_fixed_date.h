/* Dates in files, reports and logs: the ordinary calendar and digits, whatever the player's region (a Thai region would
   write the year 2569). tools/test_c_locale.py refuses a formatter made anywhere else. */
#pragma once
#import <Foundation/Foundation.h>

/* A formatter for one fixed format; a nil zone is the device's own. */
static inline NSDateFormatter *host_fixed_date_formatter(NSString *format, NSTimeZone *zone)
{
    NSDateFormatter *formatter = [[NSDateFormatter alloc] init];

    formatter.locale = [NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"];
    if (zone) formatter.timeZone = zone;
    formatter.dateFormat = format;
    return formatter;
}

/* A time of day for a line drawn with the disc's fonts, in plain letters and digits: the hours on the clock the player
   uses, 24 (15:42) or 12 (3:42 PM). A locale's own format for "the hour" (j) says which, and the current locale's
   follows the device's 24-hour setting too. */
static inline NSString *host_fixed_time_format(NSLocale *locale)
{
    NSString *hour = [NSDateFormatter dateFormatFromTemplate:@"j" options:0 locale:locale];

    return [hour containsString:@"H"] || [hour containsString:@"k"] ? @"HH:mm" : @"h:mm a";
}
