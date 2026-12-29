/* SEND LOG (host_log_send.m): the log files are sent in the order they were written, codes avoid look-alike
   characters, and the row has an empty value until pressed. Sending needs the iCloud entitlement, which a probe lacks. */
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdarg.h>
#include <unistd.h>
#include "../host/host_log_file.c"
#include "../host/host_log_redact.c"
#include "../host/host_log_send.m"


static NSString *redacted(NSString *text) {
    NSData *data = [text dataUsingEncoding:NSUTF8StringEncoding];
    size_t length = 0;
    char *result = host_log_redact(data.bytes, data.length, &length);
    assert(result);
    return [[NSString alloc] initWithBytesNoCopy:result length:length encoding:NSUTF8StringEncoding freeWhenDone:YES];
}

static void check_redaction(void) {
    char line[256];
    snprintf(line, sizeof(line), "bonjour: discovering as " HOST_LOG_PRIVATE ", version 44", "Sam's [new] iPad");
    NSDictionary<NSString *, NSString *> *changed = @{
        @(line): @"bonjour: discovering as [private], version 44",
        @"opened with [private cut off": @"opened with [private]",
        @"open [private two\nlines] then": @"open [private] then",
        @"/Users/sam/Library/x.log:12": @"/Users/[name]/Library/x.log:12",
        @"link halo:join?code=ABCD next": @"link [link] next",
        @"from 192.0.2.7:2302, 198.51.100.7": @"from [address]:2302, [address]",
        @"route fe80::1c2b:3d4e:5f60 up": @"route [address] up",
        @"radio a0:b1:c2:d3:e4:f5 up": @"radio [address] up",
        @"resolved sams-ipad.local ok": @"resolved [host] ok",
        @"resolved SAMS-IPAD.LOCAL ok": @"resolved [host] ok",
        @"link HALO:join?code=ABCD next": @"link [link] next",
        @"at '/Volumes/Sam's Disk/x.iso' ok": @"at '/Volumes/[name]/x.iso' ok",
        @"at '/Volumes/Disk' ok": @"at '/Volumes/[name]' ok",
        /* an apostrophe that ends a name, outside and inside quotes */
        @"no room on /Volumes/James' Disk": @"no room on /Volumes/[name]",
        @"can't open 'x' on /Volumes/James' Disk/x.iso now": @"can't open 'x' on /Volumes/[name]/x.iso now",
        @"at '/Volumes/James' Disk' ok": @"at '/Volumes/[name]' ok",
        /* a label's colon, straight before the address */
        @"peer:fe80::1c2b up": @"peer:[address] up",
        @"peer:::1 up": @"peer:[address] up",
        @"adapter:a4:83:e7:12:34:56 up": @"adapter:[address] up",
        @"at:12:34:56 std::add(x) ab:12:34 up": @"at:12:34:56 std::add(x) ab:12:34 up",
    };
    [changed enumerateKeysAndObjectsUsingBlock:^(NSString *before, NSString *after, BOOL *stop) {
        (void)stop;
        if (![redacted(before) isEqual:after]) {
            fprintf(stderr, "%s -> %s\n", before.UTF8String, redacted(before).UTF8String);
            abort();
        }
    }];
    for (NSString *kept in @[@"", @"at 02:41:07 frame 16.67 ms", @"2026-12-28 23:59:59", @"build 20261208.23213",
        @"version 0.6.25", @"listening on 127.0.0.1 and 0.0.0.0", @"Foo::bar", @"halo-linux: gpu 3.1 ms", @"ratio 4:3",
        @"/private/var/mobile/x", @"a locale", @"levels\\a10\\a10"]) {
        if (![redacted(kept) isEqual:kept]) {
            fprintf(stderr, "%s -> %s\n", kept.UTF8String, redacted(kept).UTF8String);
            abort();
        }
    }
}

static void check_plain_format(void) {
    char plain[64], small[8];
    host_log_plain_format("The level " HOST_LOG_PRIVATE " (" HOST_LOG_PRIVATE ".map) is %d%% done.", plain, sizeof(plain));
    assert(!strcmp(plain, "The level %s (%s.map) is %d%% done."));
    host_log_plain_format("level " HOST_LOG_PRIVATE, small, sizeof(small)); /* never half a conversion */
    assert(!strcmp(small, "level "));
}

static NSString *read_file(NSString *name) {
    return [NSString stringWithContentsOfFile:name encoding:NSUTF8StringEncoding error:nil] ?: @"";
}

int main(void) {
    @autoreleasepool {
        check_redaction();
        check_plain_format();
        NSString *folder = [NSTemporaryDirectory() stringByAppendingPathComponent:
            [NSString stringWithFormat:@"log-send-probe-%d", getpid()]];
        [NSFileManager.defaultManager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:nil];
        assert(chdir(folder.fileSystemRepresentation) == 0);

        /* the session before: kept as previous; an older previous and a rotated file go */
        [@"older\n" writeToFile:@"ios-runtime.previous.log" atomically:YES encoding:NSUTF8StringEncoding error:nil];
        [@"rotated of the last\n" writeToFile:@"ios-runtime.rotated.log" atomically:YES encoding:NSUTF8StringEncoding error:nil];
        [@"last session\n" writeToFile:@"ios-runtime.log" atomically:YES encoding:NSUTF8StringEncoding error:nil];
        FILE *log = host_log_file_open(300);
        assert(log);
        int descriptor = fileno(log);
        assert([read_file(@"ios-runtime.previous.log") isEqual:@"last session\n"]);
        assert(access("ios-runtime.rotated.log", F_OK) != 0);
        assert([read_file(@"ios-runtime.log") isEqual:@HOST_LOG_MARKER]);

        /* past the limit the log goes on in a new file, which starts with the marker too */
        host_log_file_line("first");
        for (int i = 0; i < 40; i++) host_log_file_line("a line of the current session, number x");
        host_log_file_line("the last line");
        assert(fileno(log) == descriptor);
        NSString *rotated = read_file(@"ios-runtime.rotated.log"), *current = read_file(@"ios-runtime.log");
        assert(rotated.length > 0 && rotated.length <= 300 && [rotated hasPrefix:@HOST_LOG_MARKER]); /* (the last of several rotations) */
        assert([current hasPrefix:@HOST_LOG_MARKER "(log continued"] && [current hasSuffix:@"the last line\n"]);
        assert(current.length <= 300);

        /* the files go in the order they were written, each under its name */
        NSString *all = [[NSString alloc] initWithData:combined_logs() encoding:NSUTF8StringEncoding];
        NSRange previous = [all rangeOfString:@"===== ios-runtime.previous.log"];
        NSRange middle = [all rangeOfString:@"===== ios-runtime.rotated.log"];
        NSRange last = [all rangeOfString:@"===== ios-runtime.log"];
        assert(previous.location == 0 && middle.location > previous.location && last.location > middle.location);
        assert(![all containsString:@"last session"] && [all hasSuffix:@"the last line\n"]);

        /* a log without the marker as its first bytes is from a build that did not mark names: only a line about
           it goes. A name can hold the marker, and a file can be cut inside it. */
        for (NSString *old in @[@"audio route: Sam's AirPods\n", @"audio route: Sam's AirPods\n" HOST_LOG_MARKER "Sam\n",
                                @" " HOST_LOG_MARKER "Sam\n", @"(log format 2: private", @"(log format 2: Sam\n"]) {
            [old writeToFile:@"ios-runtime.previous.log" atomically:YES encoding:NSUTF8StringEncoding error:nil];
            NSString *left = [[NSString alloc] initWithData:combined_logs() encoding:NSUTF8StringEncoding];
            NSString *start = [NSString stringWithFormat:@"===== ios-runtime.previous.log (%lu bytes) =====\n"
                "(left out: written by an older version)\n===== ios-runtime.rotated.log", (unsigned long)old.length];
            assert([left hasPrefix:start] && ![left containsString:@"Sam"]);
        }
        [@HOST_LOG_MARKER "kept" writeToFile:@"ios-runtime.previous.log" atomically:YES encoding:NSUTF8StringEncoding error:nil];
        NSString *kept = [[NSString alloc] initWithData:combined_logs() encoding:NSUTF8StringEncoding];
        assert([kept containsString:@"=====\n" HOST_LOG_MARKER "kept\n===== ios-runtime.rotated.log"]);

        /* names and addresses stay in the file on the device and are not in what is sent */
        host_log_file_line("bonjour: found " HOST_LOG_PRIVATE_OPEN "Sam's iPad] at 192.0.2.7");
        NSString *sent = [[NSString alloc] initWithData:combined_logs() encoding:NSUTF8StringEncoding];
        assert([read_file(@"ios-runtime.log") containsString:@"Sam's iPad] at 192.0.2.7"]);
        assert(![sent containsString:@"Sam"] && [sent hasSuffix:@"bonjour: found [private] at [address]\n"]);

        assert([NSString stringWithUTF8String:"SENT. CODE: "].length && new_code().length == 8);
        for (int i = 0; i < 50; i++) assert([new_code() rangeOfCharacterFromSet:
            [NSCharacterSet characterSetWithCharactersInString:@"01IOilo"]].location == NSNotFound);

        /* before a press the row's value is empty (pressing it needs the iCloud entitlement, which a probe lacks) */
        char text[96];
        host_log_send_status(text, sizeof(text));
        assert(text[0] == 0 && host_log_send_available());

        /* a session that logged nothing does not replace the previous log at the next start */
        fclose(host_log_file_open(300));
        NSString *before = read_file(@"ios-runtime.previous.log");
        assert([before hasSuffix:@"192.0.2.7\n"]);
        assert(host_log_file_open(300) && [read_file(@"ios-runtime.previous.log") isEqual:before]);
        [NSFileManager.defaultManager removeItemAtPath:folder error:nil];
    }
    puts("ok");
    return 0;
}
