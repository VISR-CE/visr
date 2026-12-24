/* host/host_text.h: text from outside the app is never nil. */
#import "host_text.h"
#include <assert.h>
#include <stdio.h>

static void reads(const char *bytes, NSString *expected) {
    NSString *text = host_text(bytes);
    if ([text isEqual:expected]) return;
    fprintf(stderr, "\"%s\" read as \"%s\"\n", bytes, text.UTF8String);
    assert(0);
}
int main(void) { @autoreleasepool {
    reads(NULL, @""); reads("", @""); reads("a10.map", @"a10.map");
    reads("Caf\xC3\xA9 \xF0\x9F\x98\x80", @"Caf\u00e9 \U0001F600");
    /* cut inside a character of two, three and four bytes */
    reads("a\xC3", @"a"); reads("a\xE5\x9C", @"a"); reads("a\xF0\x9F\x98", @"a"); reads("\xE5", @"");
    /* Latin-1, a stray continuation byte, a longer form than needed, a surrogate, a value past the last character */
    reads("Caf\xE9.map", @"Caf\uFFFD.map"); reads("\x80x", @"\uFFFDx"); reads("\xC0\xAFx", @"\uFFFD\uFFFDx");
    reads("\xED\xA0\x80x", @"\uFFFD\uFFFD\uFFFDx"); reads("\xF4\x90\x80\x80x", @"\uFFFD\uFFFD\uFFFD\uFFFDx");
    /* what a fixed buffer does to a long name */
    char name[256], cut[100];
    for (int i = 0; i < 83; i++) memcpy(name + i * 3, "\xE5\x9C\xB0", 4);
    snprintf(cut, sizeof(cut), "x%s", name);
    assert(![NSString stringWithUTF8String:cut] && host_text(cut).length == 33);
    puts("PASS: text from outside the app is never nil");
} return 0; }
