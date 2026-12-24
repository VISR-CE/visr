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
