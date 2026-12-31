/* Exercise the production searchable summary and full gzip asset without CloudKit requests. */
#include "test_wait.h"
#include <sys/stat.h>
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <assert.h>
#include <stdarg.h>
#define HALO_BENCHMARK_CLOUD "iCloud.org.steverice.visr"
#include "../host/host_benchmark_send.m"
static NSData *encode(id value) { return [NSJSONSerialization dataWithJSONObject:value options:NSJSONWritingSortedKeys error:nil]; }
static NSData *failed_encode(id self, SEL selector, id value, NSJSONWritingOptions options, NSError **error) {
    (void)self; (void)selector; (void)value; (void)options; (void)error; return nil;
}
static void verify(NSData *raw) {
    NSData *original=[raw copy];
    NSString *summary=summary_json(raw);
    assert([summary lengthOfBytesUsingEncoding:NSUTF8StringEncoding]<=512*1024);
    id parsed=[NSJSONSerialization JSONObjectWithData:[summary dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    assert([parsed isKindOfClass:NSDictionary.class]);
    assert([raw isEqual:original]);
    NSData *asset=gzipped(raw);
    assert(asset);
    NSMutableData *decoded=[NSMutableData dataWithLength:raw.length+1];
    z_stream stream={0}; assert(inflateInit2(&stream,15+32)==Z_OK);
    stream.next_in=(Bytef *)asset.bytes; stream.avail_in=(uInt)asset.length;
    stream.next_out=decoded.mutableBytes; stream.avail_out=(uInt)decoded.length;
    assert(inflate(&stream,Z_FINISH)==Z_STREAM_END); decoded.length=stream.total_out; inflateEnd(&stream);
    assert([decoded isEqual:original]);
}
/* A worker wait must not pump unrelated callbacks from its run loop. */
static void verify_background_wait(void) {
    dispatch_group_t group = dispatch_group_create();
    dispatch_group_async(group, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            dispatch_semaphore_t done = dispatch_semaphore_create(0);
            __block BOOL timer_fired = NO;
            NSTimer *timer = [NSTimer timerWithTimeInterval:0.001 repeats:NO block:^(NSTimer *timer) {
                (void)timer;
                timer_fired = YES;
            }];
            [NSRunLoop.currentRunLoop addTimer:timer forMode:NSDefaultRunLoopMode];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 30 * NSEC_PER_MSEC),
                dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ dispatch_semaphore_signal(done); });
            assert(wait_for(done, CFAbsoluteTimeGetCurrent() + TEST_WAIT_CAP_SECONDS));
            assert(!timer_fired && "Background upload waits must not pump the worker run loop");
            [timer invalidate];
            assert(!wait_for(done, CFAbsoluteTimeGetCurrent() + 0.001));   /* TEST_WAIT_SHORT_ON_PURPOSE: the semaphore is drained, so nothing may arrive */
            dispatch_semaphore_signal(done);
            assert(wait_for(done, CFAbsoluteTimeGetCurrent() - 1));
        }
    });
    dispatch_group_wait(group, DISPATCH_TIME_FOREVER);
}
/* a saved report that holds a display's own name leaves without it, at every depth; one that holds none is unchanged */
static void verify_display_kinds(void) {
    NSString *own=@"Someone's Living Room TV";
    NSDictionary *named=@{ @"kind":@"external", @"name":own, @"width":@1920 };
    NSData *saved=encode(@{ @"code":@"OLD", @"output":named, @"runs":@[],
        @"variant_reports":@[@{ @"output":named, @"output_reports":@[@{ @"output":named }] }],
        @"shader_output_intervals":@[@{ @"output":named }] });
    NSData *sent=report_to_send(saved);
    assert([sent rangeOfData:[@"Living Room" dataUsingEncoding:NSUTF8StringEncoding] options:0 range:NSMakeRange(0,sent.length)].location==NSNotFound);
    NSDictionary *whole=[NSJSONSerialization JSONObjectWithData:sent options:0 error:nil];
    assert([whole[@"output"] isEqual:(@{ @"kind":@"external", @"name":@"other", @"width":@1920 })]);
    assert([whole[@"variant_reports"][0][@"output_reports"][0][@"output"][@"name"] isEqual:@"other"]);
    assert(![summary_json(sent) containsString:@"Living Room"]);
    NSDictionary *old=[NSJSONSerialization JSONObjectWithData:report_to_send(encode(@{ @"output":@{ @"kind":@"builtin", @"name":@"" } })) options:0 error:nil];
    assert([old[@"output"][@"name"] isEqual:@"built-in"]);
    for(NSString *kind in @[@"HDMI",@"AirPlay",@"other"]) {
        NSData *clean=encode(@{ @"output":@{ @"kind":@"external", @"name":kind }, @"runs":@[] });
        assert([report_to_send(clean) isEqual:clean]);
    }
    assert(!report_to_send([@"[1]" dataUsingEncoding:NSUTF8StringEncoding]));
}
/* the other text an earlier build copied into a report as it stood: a map's name, the system's wording of a catalog
   failure, and what the settings file said */
static void verify_free_text(void) {
    NSString *own=@"someones own words";
    NSDictionary *graphics=@{ @"available":@YES, @"last":@{}, @"first":@{ @"schema":@1,
        @"values":@{ @"display.anti_aliasing":own, @"display.render_scale":@"0.75", @"display.vsync":@YES } } };
    NSDictionary *run=@{ @"map":@"a10", @"graphics":graphics, @"shader_capture":@{ @"map":own, @"status":@"invalid_map" },
        @"settings":@{ @"display.anti_aliasing":own, @"display.frame_rate":@"60", @"model_lod":@"max", @"upscaler_requested":@"metalfx" } };
    NSDictionary *pass=@{ @"code":@"OLD", @"requested_output":own, @"runs":@[run],
        @"benchmark_catalog":@{ @"status":@"unavailable", @"sha256":@"", @"note":[@"The file could not be opened: " stringByAppendingString:own] } };
    NSData *sent=report_to_send(encode(@{ @"code":@"OLD", @"runs":@[run], @"variant_reports":@[pass] }));
    assert([sent rangeOfData:[own dataUsingEncoding:NSUTF8StringEncoding] options:0 range:NSMakeRange(0,sent.length)].location==NSNotFound);
    NSDictionary *whole=[NSJSONSerialization JSONObjectWithData:sent options:0 error:nil], *old=whole[@"variant_reports"][0];
    assert([old[@"requested_output"] isEqual:@"other"]);
    assert([old[@"benchmark_catalog"][@"note"] isEqual:HOST_REPORT_CATALOG_UNLOADED]);
    assert([old[@"runs"][0][@"shader_capture"] isEqual:(@{ @"map":@"other", @"status":@"invalid_map" })]);
    assert([old[@"runs"][0][@"settings"] isEqual:(@{ @"display.anti_aliasing":@"other", @"display.frame_rate":@"60",
        @"model_lod":@"max", @"upscaler_requested":@"metalfx" })]);
    assert([old[@"runs"][0][@"graphics"][@"first"][@"values"] isEqual:(@{ @"display.anti_aliasing":@"other",
        @"display.render_scale":@"0.75", @"display.vsync":@YES })]);
    /* what this build writes is what it sends, byte for byte */
    for(NSString *note in @[@"", HOST_REPORT_CATALOG_TOO_MANY, HOST_REPORT_CATALOG_UNLOADED, HOST_REPORT_CATALOG_MISMATCH,
        HOST_REPORT_CATALOG_OVERFLOW, HOST_REPORT_CATALOG_NO_MATCH]) {
        NSData *clean=encode(@{ @"code":@"NEW", @"requested_output":@"native", @"benchmark_catalog":@{ @"note":note },
            @"runs":@[@{ @"map":@"a10", @"shader_capture":@{ @"map":@"bloodgulch", @"status":@"ok" },
                @"graphics":@{ @"first":@{ @"values":@{ @"display.anti_aliasing":@"smaa" } }, @"last":@{} },
                @"settings":@{ @"display.anti_aliasing":@"smaa", @"model_lod":@"max", @"upscaler_requested":@"metalfx" } }] });
        assert([report_to_send(clean) isEqual:clean]);
    }
    /* a block of an unexpected type passes through instead of stopping the report */
    NSData *odd=encode(@{ @"runs":@[@{ @"graphics":@"none", @"settings":@[], @"shader_capture":@1 }], @"benchmark_catalog":@"none", @"output":@[] });
    assert([report_to_send(odd) isEqual:odd]);
}
/* A saved report that is damaged can never be sent: the ones after it still go, it stays on the device, and the next
   menu does not try it again. A report that merely failed to go stops the pass and is tried again. */
static void verify_damaged_report(void) {
    NSString *folder=[NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    NSMutableArray *damaged=[@[@"", @"{\"code\":\"CUT\",\"ru", @"[]", @"{\"code\":7,\"runs\":[]}", @"{\"code\":\"X\",\"runs\":3}"] mutableCopy];
    /* whole, but with a field the CloudKit record cannot take */
    for(NSString *field in @[@"\"mode\":null", @"\"started\":7", @"\"format\":\"1\"", @"\"suite\":[]", @"\"device\":[]", @"\"app\":\"1.0\"",
        @"\"flags\":3", @"\"flags\":[\"hot\",3]", @"\"device\":{\"model\":1}", @"\"device\":{\"platform\":null}", @"\"device\":{\"os\":27}",
        @"\"app\":{\"version\":1}", @"\"app\":{\"build\":2}"])
        [damaged addObject:[NSString stringWithFormat:@"{\"code\":\"X\",\"runs\":[],%@}",field]];
    NSMutableArray *kept=[NSMutableArray array];
    NSData *good=[@"{\"code\":\"GOOD\",\"runs\":[]}" dataUsingEncoding:NSUTF8StringEncoding];
    assert(host_benchmark_outbox_sendable(good) && host_benchmark_outbox_sendable([@"{\"code\":\"X\",\"runs\":[],\"format\":1,\"suite\":2,\"mode\":\"quick\","
        "\"started\":\"2026-12-31T00:00Z\",\"device\":{\"model\":\"m\",\"platform\":\"p\",\"os\":\"27.0.0\"},\"app\":{\"version\":\"1\",\"build\":\"2\"},"
        "\"flags\":[\"hot\"]}" dataUsingEncoding:NSUTF8StringEncoding]));
    NSString *last=host_benchmark_outbox_store(folder,good,nil);
    assert(last);
    for(NSUInteger i=0;i<damaged.count;i++) { /* (named to come before the good one) */
        NSString *path=[folder stringByAppendingPathComponent:[NSString stringWithFormat:@"benchmark-!%lu.json",(unsigned long)i]];
        assert([path compare:last]==NSOrderedAscending);
        assert([damaged[i] writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:nil]);
        [kept addObject:path];
    }
    /* one that cannot be read now is passed over too, but stays pending: it is not known to be damaged */
    NSString *locked=[folder stringByAppendingPathComponent:@"benchmark-!locked.json"];
    assert([good writeToFile:locked atomically:YES] && !chmod(locked.fileSystemRepresentation,0));
    __block NSUInteger tried=0;
    BOOL (^offline)(NSData *,NSString *,double)=^BOOL(NSData *data,NSString *name,double left) {
        (void)name; assert(left>0 && [data isEqual:good]); tried++; return NO;
    };
    assert(send_pending(host_benchmark_outbox_pending(folder),60,offline).count==0 && tried==1);
    assert(([host_benchmark_outbox_pending(folder) isEqual:@[locked,last]]));
    NSArray *sent=send_pending(host_benchmark_outbox_pending(folder),60,^BOOL(NSData *data,NSString *name,double left) {
        (void)data; (void)name; (void)left; return YES;
    });
    assert([sent isEqual:@[last]] && [host_benchmark_outbox_pending(folder) isEqual:@[locked]]);
    for(NSUInteger i=0;i<damaged.count;i++)
        assert([[NSString stringWithContentsOfFile:kept[i] encoding:NSUTF8StringEncoding error:nil] isEqual:damaged[i]] &&
            ![NSFileManager.defaultManager fileExistsAtPath:[kept[i] stringByAppendingPathExtension:@"sent"]]);
    assert([NSFileManager.defaultManager removeItemAtPath:folder error:nil]);
}
int main(int argc, char **argv) { @autoreleasepool {
    verify_background_wait();
    verify_display_kinds();
    verify_free_text();
    verify_damaged_report();
    NSString *trace=[@"A" stringByPaddingToLength:9*1024*1024 withString:@"A" startingAtIndex:0];
    NSDictionary *report=@{ @"code":@"LARGE", @"format":@1, @"suite":@3, @"mode":@"full-unified",
        @"flags":@[@"finished_early"], @"runs":@[@{ @"index":@0, @"scene":@"a10", @"status":@"partial",
        @"presentation":@{ @"positive":@100, @"trace":@{ @"status":@"ok", @"encoding":@"zlib+base64", @"data":trace } } }] };
    NSData *raw=encode(report); verify(raw);
    NSDictionary *summary=[NSJSONSerialization JSONObjectWithData:[summary_json(raw) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    NSDictionary *stripped=summary[@"runs"][0][@"presentation"][@"trace"];
    assert(!stripped[@"data"] && [stripped[@"encoded_bytes"] unsignedIntegerValue]==trace.length);
    assert([stripped[@"encoding"] isEqual:@"zlib+base64"] && [stripped[@"encoded_sha256"] length]==64);
    assert([stripped[@"payload_location"] isEqual:@"report_asset"]);
    assert([summary[@"runs"][0][@"presentation"][@"positive"] isEqual:@100]);
    NSMutableDictionary *nested=[report mutableCopy];
    nested[@"shader_output_intervals"]=@[@{ @"runs":report[@"runs"] }];
    NSData *nested_raw=encode(nested); verify(nested_raw);
    NSDictionary *nested_summary=[NSJSONSerialization JSONObjectWithData:[summary_json(nested_raw) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    assert(!nested_summary[@"shader_output_intervals"][0][@"runs"][0][@"presentation"][@"trace"][@"data"]);
    NSMutableDictionary *graphics=[report mutableCopy]; graphics[@"graphics"]=trace;
    NSData *huge=encode(graphics); verify(huge);
    NSDictionary *compact=[NSJSONSerialization JSONObjectWithData:[summary_json(huge) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    assert([compact[@"summary_status"] isEqual:@"compact"] && [compact[@"code"] isEqual:@"LARGE"]);
    assert([compact[@"run_count"] isEqual:@1] && [compact[@"runs"][0][@"status"] isEqual:@"partial"]);
    assert([compact[@"detail_asset_field"] isEqual:@"report"]);
    assert([compact[@"flags"] containsObject:@"finished_early"] && [compact[@"statuses_omitted"] isEqual:@0]);
    NSMutableDictionary *many=[graphics mutableCopy];
    NSMutableArray *rows=[NSMutableArray array];
    for(int i=0;i<100;i++)[rows addObject:@{ @"index":@(i), @"scene":@"a10", @"status":@"partial" }];
    many[@"runs"]=rows;
    NSData *many_raw=encode(many); verify(many_raw);
    NSDictionary *limited=[NSJSONSerialization JSONObjectWithData:[summary_json(many_raw) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    assert([limited[@"run_count"] isEqual:@100] && [limited[@"runs"] count]==64 && [limited[@"statuses_omitted"] isEqual:@36]);
    assert([limited[@"completion"] isEqual:@"finished_early"]);

    /* A display-variant suite (three variants of fifteen cases, each run the size of a real one: frame series and a
       presentation trace): the last report carries the first two passes, the searchable summary stays far below
       CloudKit's limit and names every pass, and the asset round-trips every byte. */
    NSString *series=[@"0" stringByPaddingToLength:21*1024 withString:@"0" startingAtIndex:0];
    NSString *presentation_trace=[@"B" stringByPaddingToLength:250*1024 withString:@"B" startingAtIndex:0];
    NSMutableArray *passes=[NSMutableArray array];
    NSArray *variant_ids=@[@"out-720",@"out-1080-bilinear",@"out-1080-metalfx"];
    for(int pass=0;pass<3;pass++) {
        NSMutableArray *pass_runs=[NSMutableArray array];
        for(int i=0;i<15;i++)[pass_runs addObject:@{ @"index":@(i), @"scene":[NSString stringWithFormat:@"case-%02d",i],
            @"status":@"ok", @"variant":variant_ids[pass], @"frame_interval":series, @"frame_cpu":series, @"frame_gpu":series,
            @"frame_render":series, @"frame_simulation":series, @"frame_ticks":series,
            @"output":@{ @"width":@3840, @"height":@2160, @"drawable_width":@1280, @"drawable_height":@720 },
            @"presentation":@{ @"trace":@{ @"status":@"ok", @"data":presentation_trace } } }];
        NSMutableDictionary *one=[@{ @"code":[NSString stringWithFormat:@"PASS%d",pass], @"format":@1, @"mode":@"full-unified",
            @"flags":@[], @"runs":pass_runs, @"shader_dependency_candidates":@[series], @"shader_output_intervals":@[],
            @"variant":@{ @"id":variant_ids[pass], @"index":@(pass), @"count":@3, @"settings":@{} } } mutableCopy];
        if(pass==2)one[@"variant_reports"]=[passes copy];
        [passes addObject:one];
    }
    NSData *variant_raw=encode(passes[2]); verify(variant_raw);
    assert(variant_raw.length>15*1024*1024);
    NSString *variant_text=summary_json(variant_raw);
    assert([variant_text lengthOfBytesUsingEncoding:NSUTF8StringEncoding]<64*1024);
    NSDictionary *variant_summary=[NSJSONSerialization JSONObjectWithData:[variant_text dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    NSArray *named=variant_summary[@"variant_passes"];
    assert(named.count==3 && [named[0][@"variant"] isEqual:@"out-720"] && [named[2][@"variant"] isEqual:@"out-1080-metalfx"]);
    assert([named[1][@"run_count"] isEqual:@15] && [named[1][@"runs"] count]==15 && [named[1][@"code"] isEqual:@"PASS1"]);
    printf("variant suite summary: %lu -> %lu UTF-8 bytes\n",(unsigned long)variant_raw.length,
        (unsigned long)[variant_text lengthOfBytesUsingEncoding:NSUTF8StringEncoding]);

    assert([summary_json([@"invalid" dataUsingEncoding:NSUTF8StringEncoding]) length]==0);
    assert([summary_json([@"[]" dataUsingEncoding:NSUTF8StringEncoding]) length]==0);
    Method method=class_getClassMethod(NSJSONSerialization.class,@selector(dataWithJSONObject:options:error:));
    IMP previous=method_setImplementation(method,(IMP)failed_encode);
    NSString *failed=summary_json(raw);
    method_setImplementation(method,previous);
    assert([failed containsString:@"serialization_failed"] && [raw isEqual:encode(report)]);
    if(argc>1) {
        NSData *fleet=[NSData dataWithContentsOfFile:@(argv[1])]; assert(fleet); verify(fleet);
        printf("real fleet summary: %lu -> %lu UTF-8 bytes; full asset round-trip identical\n",(unsigned long)fleet.length,
            (unsigned long)[summary_json(fleet) lengthOfBytesUsingEncoding:NSUTF8StringEncoding]);
    }
    puts("benchmark summary: PASS (large trace, compact fallback, raw asset and serialization failures)");
} }
