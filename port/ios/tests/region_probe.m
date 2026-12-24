/* The player's region does not reach C's number parsing and printing (bug class: 1,5 for 1.5). Run by
   tools/test_c_locale.py as: region-probe REGION -AppleLocale REGION, which gives this process that region. */
#import <Foundation/Foundation.h>
#include <locale.h>
#include <stdio.h>
#include <string.h>
#include "capture_settings.h"
#include "host_fixed_date.h"

#define CHECK(...) do { if (!(__VA_ARGS__)) { fprintf(stderr, "FAIL %s: %s\n", argv[1], #__VA_ARGS__); return 1; } } while (0)

int main(int argc, char **argv)
{
    @autoreleasepool {
        const struct capture_setting real = { "test.real", CAPTURE_SETTING_REAL, "0" };
        char text[64];

        if (argc < 2) return 2;
        /* the region is in force: Foundation answers with it */
        CHECK([NSLocale.currentLocale.localeIdentifier hasPrefix:@(argv[1])]);
        CHECK(!strcmp(setlocale(LC_ALL, NULL), "C"));
        capture_setting_effective(&real, "1.5", text, sizeof(text));
        CHECK(!strcmp(text, "1.5"));
        /* a date for a file is in the ordinary calendar and digits, and reads back */
        NSDate *day = [NSDate dateWithTimeIntervalSince1970:86400];
        NSDateFormatter *minutes = host_fixed_date_formatter(@"yyyy-MM-dd'T'HH:mm'Z'", [NSTimeZone timeZoneForSecondsFromGMT:0]);
        CHECK([[minutes stringFromDate:day] isEqual:@"1970-01-02T00:00Z"]);
        CHECK([[minutes dateFromString:@"1970-01-02T00:00Z"] isEqual:day]);
        CHECK([[NSString stringWithFormat:@"%.2f", 1.5] isEqual:@"1.50"]);
    }
    return 0;
}
