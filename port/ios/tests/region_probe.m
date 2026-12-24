/* The player's region does not reach C's number parsing and printing (bug class: 1,5 for 1.5). Run by
   tools/test_c_locale.py as: region-probe REGION -AppleLocale REGION, which gives this process that region. */
#import <Foundation/Foundation.h>
#include <locale.h>
#include <stdio.h>
#include <string.h>
#include "capture_settings.h"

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
        CHECK([[NSString stringWithFormat:@"%.2f", 1.5] isEqual:@"1.50"]);
    }
    return 0;
}
