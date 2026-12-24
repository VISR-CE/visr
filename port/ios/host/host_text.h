/* Apache-2.0. Text from outside the app (a file name in a disc image, a map or player name, an error built from one) as
   an NSString. @(text) and stringWithUTF8String: give nil for bytes that are not UTF-8, which includes text that
   snprintf cut inside a character, and nil in a dictionary, an array or some setters throws. %s in an NSString format
   reads the bytes as Mac Roman: use %@ with host_text. */
#ifndef HALO_HOST_TEXT_H
#define HALO_HOST_TEXT_H
#import <Foundation/Foundation.h>
#include <string.h>

/* the bytes of the UTF-8 character at `text` (which ends at a zero byte), 0 if they are not one; `*cut` is set when
   the text ends inside it */
static inline size_t host_text_character(const unsigned char *text, int *cut) {
    unsigned char first = text[0], low = 0x80, high = 0xBF;
    size_t length = first < 0x80 ? 1 : first >= 0xC2 && first <= 0xDF ? 2 : (first & 0xF0) == 0xE0 ? 3 :
        first >= 0xF0 && first <= 0xF4 ? 4 : 0, index;
    /* (longer forms than needed, surrogates and values past U+10FFFF) */
    if (first == 0xE0) low = 0xA0; else if (first == 0xED) high = 0x9F;
    else if (first == 0xF0) low = 0x90; else if (first == 0xF4) high = 0x8F;
    for (index = 1; index < length; index++, low = 0x80, high = 0xBF)
        if (text[index] < low || text[index] > high) { *cut = !text[index]; return 0; }
    return length;
}

/* never nil: a character cut off at the end is left out, any other bad byte reads as U+FFFD, and NULL is empty */
static inline NSString *host_text(const char *text) {
    NSString *whole = text ? [[NSString alloc] initWithBytes:text length:strlen(text) encoding:NSUTF8StringEncoding] : @"";
    if (whole) return whole;
    NSMutableData *good = [NSMutableData data];
    for (const unsigned char *at = (const unsigned char *)text; *at;) {
        int cut = 0;
        size_t length = host_text_character(at, &cut);
        if (cut) break;
        if (length) [good appendBytes:at length:length]; else [good appendBytes:"\xEF\xBF\xBD" length:3];
        at += length ? length : 1;
    }
    return [[NSString alloc] initWithData:good encoding:NSUTF8StringEncoding] ?: @"";
}
#endif
