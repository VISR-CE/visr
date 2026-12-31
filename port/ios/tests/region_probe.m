/* The player's region does not reach C's number parsing and printing (bug class: 1,5 for 1.5). Run by
   tools/test_c_locale.py as: region-probe REGION -AppleLocale REGION, which gives this process that region. */
#import <Foundation/Foundation.h>
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(...) do { if (!(__VA_ARGS__)) { fprintf(stderr, "FAIL %s: %s\n", argv[1], #__VA_ARGS__); return 1; } } while (0)

int main(int argc, char **argv)
{
    @autoreleasepool {
        char text[64];

        if (argc < 2) return 2;
        /* the region is in force: Foundation answers with it */
        CHECK([NSLocale.currentLocale.localeIdentifier hasPrefix:@(argv[1])]);
        CHECK(!strcmp(setlocale(LC_ALL, NULL), "C"));
        CHECK(strtod("1.5", NULL) == 1.5);
        snprintf(text, sizeof(text), "%.1f", 1.5);
        CHECK(!strcmp(text, "1.5"));
        CHECK([[NSString stringWithFormat:@"%.2f", 1.5] isEqual:@"1.50"]);
    }
    return 0;
}
